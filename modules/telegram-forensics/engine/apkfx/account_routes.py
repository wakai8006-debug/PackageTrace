"""Apply account ownership checks to every TG account endpoint in one place."""
import asyncio
from functools import wraps
import inspect
import re
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Body, HTTPException
from fastapi.routing import APIRoute, request_response
from starlette.concurrency import run_in_threadpool
from . import telegram_mgr as tm
from . import account_isolation as iso


def install(app):
    def idle(entry, all_cases=False):
        from . import folder_delivery
        if any(folder_delivery.busy(e) for e in (iso.related(entry) if all_cases else [entry])):raise HTTPException(409,'请等待文件夹交付完成或取消交付')
        retention=getattr(app.state,'retention',None)
        if retention and retention.busy(entry['account_id']):raise HTTPException(409,'请先暂停此登录身份的持续留存')
        from . import message_index
        if any(message_index.building(e) for e in (iso.related(entry) if all_cases else [entry])):raise HTTPException(409,'请等待本地索引更新完成')
        manager = app.state.tg_sync
        pool = getattr(app.state, 'account_pool', None)
        for item in iso.related(entry) if all_cases else [entry]:
            jobs = pool.jobs(item['account_id']) if pool else [tm._active_job_for_account(item['account_id']) or {}]
            if manager.status(item['account_id']).get('state') in ('checking','downloading','waiting','stopping','retrying') or any(j.get('status') in ('running','queued') for j in jobs):
                raise HTTPException(409, '请先暂停此身份在相关案件中的采集与同步')

    @app.post('/api/tg/accounts/{name}/associate')
    def associate(name: str, payload: dict = Body(...)):
        return iso.associate(name, str(payload.get('case_id') or ''))

    @app.patch('/api/tg/accounts/{name}/association')
    def association(name: str, payload: dict = Body(...)):
        if not isinstance(payload.get('linked'), bool): raise ValueError('请选择解除或恢复关联')
        entry = iso.lookup(name)
        idle(entry)
        gate = iso.lock_for(entry)
        if not gate.acquire(False): raise HTTPException(409, '同一登录身份正在连接，请稍后重试')
        try: return iso.set_association(name, payload['linked'])
        finally: gate.release()

    @app.post('/api/tg/accounts')
    def create(payload: dict = Body(...)):
        return iso.create_account(str(payload.get('case_id') or ''), payload.get('display_name'))

    @app.patch('/api/tg/accounts/{name}')
    def rename(name: str, payload: dict = Body(...)):
        return iso.rename(name, payload.get('display_name'))

    @app.get('/api/tg/account-center')
    def center():
        rows = tm.list_accounts()
        manager = app.state.tg_sync
        pool = getattr(app.state,'account_pool',None)
        for row in rows:
            entry = iso.lookup(row['account_id'])
            try:
                row['sync'] = manager.status(row['account_id'])
                row['runtime'] = pool.snapshot(row['account_id'])['runtime'] if pool else {'isolated':False,'state':'shared'}
            except (ValueError,OSError) as exc:
                row['sync']={'state':'error','message':str(exc)}
                row['runtime']={'isolated':bool(pool),'state':'blocked','pid':None}
            row['job'] = next((j for j in pool.jobs(row['account_id']) if j.get('status') in ('running','queued')),None) if pool else tm._active_job_for_account(row['account_id'])
            row['connection_busy'] = iso.lock_for(entry).locked()
            row['case_title'] = tm._case_registry().get(entry['case_id'], {}).get('title') or entry['case_id']
        return {'accounts': rows, 'cases': tm.list_cases()}

    @app.post('/api/tg/accounts/{name}/restart-process')
    async def restart_process(name: str, payload:dict=Body(...)):
        pool=getattr(app.state,'account_pool',None)
        if not pool: raise HTTPException(409,'当前运行方式没有独立账号进程')
        if payload.get('confirm') is not True: raise HTTPException(422,'需确认暂停当前账号任务并重启')
        retention=getattr(app.state,'retention',None)
        if retention and retention.busy(name):raise HTTPException(409,'请先暂停持续留存，再重启账号进程')
        from . import folder_delivery
        if folder_delivery.busy(iso.lookup(name)):raise HTTPException(409,'请等待文件夹交付完成')
        from . import message_index
        if message_index.building(iso.lookup(name)):raise HTTPException(409,'请等待本地索引更新完成')
        return await asyncio.to_thread(pool.restart,name)

    @app.get('/api/tg/accounts/{name}/connection')
    def connection(name: str):
        entry = iso.lookup(name)
        config = iso.credential_config(entry)
        proxy = urlparse(config.get('proxy_url') or '')
        return {'api_id': config['api_id'], 'has_proxy': bool(proxy.hostname),
                'proxy_display': f'{proxy.scheme}://{proxy.hostname}:{proxy.port}' if proxy.hostname else '',
                'credential_storage': 'windows_dpapi'}

    @app.patch('/api/tg/accounts/{name}/connection')
    def save_connection(name: str, payload: dict = Body(...)):
        entry = iso.lookup(name)
        idle(entry, True)
        manager = app.state.tg_sync
        gate = iso.lock_for(entry)
        if not gate.acquire(False): raise HTTPException(409, '请先停止此账号的连接')
        try:
            if tm._active_job_for_account(entry['account_id']) or manager.status(name)['state'] in ('checking','downloading','waiting','stopping','retrying'):
                raise HTTPException(409, '请先停止此账号的采集或同步')
            config = dict(iso.credential_config(entry))
            raw = str(payload.get('proxy_url') or '').strip()
            if raw:
                proxy = urlparse(raw)
                if proxy.scheme not in ('socks5','socks4','http') or not proxy.hostname or not proxy.port:
                    raise ValueError('代理地址格式无效')
            config['proxy_url'] = raw
            iso.write_vault(entry, connection=config)
            iso.record_event(entry, 'connection_updated', proxy_enabled=bool(raw))
            return connection(name)
        finally: gate.release()

    @app.post('/api/tg/accounts/{name}/verify')
    async def verify(name: str):
        entry = iso.lookup(name)
        if entry.get('status') == 'revoked': raise ValueError('请先重新授权账号')
        client = tm._telethon_client(entry)
        try:
            await asyncio.wait_for(client.connect(), 30)
            if not await client.is_user_authorized(): raise ValueError('登录凭据未授权或已失效')
            me = await client.get_me()
            iso.bind_identity(entry, me)
            return {'verified': True, 'account_id': entry['account_id'], 'telegram_user_id': str(me.id)}
        finally:
            await client.disconnect()

    # Wrap validated endpoint arguments, not global "current account" state.
    # This survives concurrent tabs and separate polling requests.
    for route in list(app.routes):
        if not isinstance(route, APIRoute) or not route.path.startswith('/api/tg/'):
            continue
        original = route.dependant.call
        path = route.path

        def guarded(fn, route_path):
            @wraps(fn)
            async def call(**kwargs):
                entry = None
                try:
                    if kwargs.get('name'):
                        entry = iso.lookup(kwargs['name'])
                        if getattr(app.state,'account_id','') and entry['account_id'] != app.state.account_id:
                            raise HTTPException(403,'请求不属于此账号进程')
                        iso.root_for(entry)
                        if kwargs.get('case_id') and kwargs['case_id'] != entry['case_id']:
                            raise HTTPException(403, '账号不属于指定案件')
                        kwargs['name'] = entry['name']
                    if 'job_id' in kwargs:
                        if not re.fullmatch(r'[0-9a-f]{32}', kwargs['job_id']):
                            raise HTTPException(422, '任务编号无效')
                        job = tm._JOBS.get(kwargs['job_id']) or tm._read_json(str(Path(tm._JOB_DIR)/(kwargs['job_id']+'.json')),{})
                        if not entry or job.get('account_id') != entry['account_id']:
                            raise HTTPException(403, '任务不属于当前账号')
                    if entry:
                        auth_route = route_path in ('/api/tg/import-key','/api/tg/import-backup','/api/tg/import-tgnet','/api/tg/phone/send','/api/tg/phone/verify','/api/tg/qr/start','/api/tg/qr/password')
                        if auth_route:
                            iso.require_link(entry)
                            if iso.identity_id(entry) != entry['account_id']:
                                raise ValueError('此案件复用原身份授权，请在原账号档案重新授权')
                        if route_path == '/api/tg/accounts/{name}' and fn.__name__ == 'tg_delete_account': idle(entry, True)
                        if auth_route: idle(entry, True)
                        if route_path in ('/api/tg/import-key','/api/tg/import-backup','/api/tg/import-tgnet','/api/tg/phone/send','/api/tg/qr/start'):
                            if tm._active_job_for_account(entry['account_id']) or app.state.tg_sync.status(entry['account_id'])['state'] in ('checking','downloading','waiting','stopping','retrying'):
                                raise HTTPException(409, '请先停止此账号的采集或同步，再重新授权')
                        batch = kwargs.get('acquisition_id') or (kwargs.get('payload') or {}).get('acquisition_id')
                        if batch: tm.acquisition_record(entry['name'], batch)
                        # Validate archive pointers before any read/export/OCR.
                        if any(token in route_path for token in ('/data/', '/export/', '/search/', '/ocr/', '/dump-file', 'sensitive-findings', 'victim-matches', '/acquisitions')):
                            for row in tm.list_acquisitions(entry['name']):
                                expected = (Path(tm.ACCOUNTS_DIR)/'dumps'/tm._safe_component(entry['name'])) if row.get('legacy') else (iso.root_for(entry)/'acquisitions'/tm._safe_component(row.get('acquisition_id') or ''))
                                if row.get('root') and Path(tm._resolve_archive_reference(row['root'])).resolve() != expected.resolve():
                                    raise ValueError('封存目录与批次编号不一致')
                                for key in ('root','result','request','manifest','view_md','view_html'):
                                    if row.get(key): iso.owned_file(entry, tm._resolve_archive_reference(row[key]))
                    result = await fn(**kwargs) if inspect.iscoroutinefunction(fn) else await run_in_threadpool(fn, **kwargs)
                    if entry and route_path in ('/api/tg/import-key','/api/tg/import-backup','/api/tg/import-tgnet'):
                        return tm._account_summary(iso.lookup(entry['account_id']))
                    return result
                except HTTPException: raise
                except (FileNotFoundError, KeyError) as exc:
                    raise HTTPException(404, '当前账号中未找到指定记录') from exc
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
            return call
        route.dependant.call = guarded(original, path)
        route.dependant.__dict__.pop('is_coroutine_callable', None)
        def check_request(handler, route_path):
            async def checked(request):
                ref = request.path_params.get('name') or request.query_params.get('name')
                pool=getattr(app.state,'account_pool',None)
                form_route=route_path in ('/api/tg/import-key','/api/tg/import-backup','/api/tg/import-tgnet','/api/tg/phone/send','/api/tg/phone/verify','/api/tg/qr/start','/api/tg/qr/password','/api/tg/dump')
                if (pool or getattr(app.state,'account_id','')) and form_route and not ref:
                    if int(request.headers.get('content-length') or 0)>1024*1024:
                        raise HTTPException(422,'大文件导入需在网址参数中指定账号编号，请刷新界面后重试')
                    body=bytearray()
                    async for chunk in request.stream():
                        body.extend(chunk)
                        if len(body)>1024*1024: raise HTTPException(413,'请通过账号导入界面提交大文件')
                    request._body=bytes(body)
                    ref=(await request.form()).get('name')
                case_id = request.query_params.get('case_id') or request.headers.get('x-tg-case-id')
                scope_id = request.headers.get('x-tg-account-id')
                if ref and (case_id or scope_id):
                    try: entry = iso.lookup(ref)
                    except ValueError as exc: raise HTTPException(404, str(exc)) from exc
                    if (case_id and entry['case_id'] != case_id) or (scope_id and entry['account_id'] != scope_id):
                        raise HTTPException(403, '请求与当前案件或账号范围不一致')
                child_id=getattr(app.state,'account_id','')
                if child_id:
                    if not ref or iso.lookup(ref)['account_id']!=child_id:
                        raise HTTPException(403,'请求不属于此账号进程')
                parent_route = route_path in ('/api/tg/accounts/{name}/restart-process','/api/tg/accounts/{name}/associate','/api/tg/accounts/{name}/association','/api/tg/accounts/{name}/connection') or (route_path == '/api/tg/accounts/{name}' and request.method == 'DELETE')
                parent_route = parent_route or route_path.startswith(('/api/tg/retention/','/api/tg/delivery/'))
                if pool and ref and not parent_route:
                    try: iso.root_for(iso.lookup(ref))
                    except ValueError as exc: raise HTTPException(422,str(exc)) from exc
                    if form_route and route_path != '/api/tg/dump': idle(iso.lookup(ref), True)
                    return await pool.forward(request,ref)
                if pool and route_path=='/api/tg/jobs':
                    from fastapi.responses import JSONResponse
                    return JSONResponse(pool.jobs())
                return await handler(request)
            return checked
        route.app = request_response(check_request(route.get_route_handler(),path))
