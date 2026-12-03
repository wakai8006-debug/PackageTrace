"""Memory-only online views and explicit, append-only incremental subscriptions."""
import asyncio
from contextlib import asynccontextmanager
import copy
from pathlib import Path
import threading
import time
import shutil

from fastapi import Body, HTTPException
from . import telegram_mgr as tm
from . import account_isolation as isolation


def account(name):
    entry = isolation.lookup(name)
    isolation.require_link(entry)
    if isolation.identity_owner(entry).get('status') == 'revoked': raise ValueError('账号凭据已撤销，请重新授权')
    return entry


def memory_client(name):
    """Read existing authorization without letting preview cache entities on disk."""
    entry = account(name)
    session = isolation.make_session(entry, readonly=True)
    if not session.auth_key: raise ValueError('尚无可用登录凭据，请先授权账号')
    client = tm._telethon_client(entry, session=session)
    client.flood_sleep_threshold = 0
    return client


@asynccontextmanager
async def connection(name):
    client = memory_client(name)
    try:
        await client.connect()
        if not await client.is_user_authorized(): raise ValueError('Telegram 授权已失效，请重新登录')
        yield client
    finally:
        await client.disconnect()


async def online_dialogs(name, limit=500):
    async with connection(name) as client:
        rows = []
        async for d in client.iter_dialogs(limit=limit + 1):
            rows.append({'id': int(d.id), 'name': d.name or str(d.id), 'unread': d.unread_count,
                         'is_group': d.is_group, 'is_channel': d.is_channel,
                         'date': tm._tg_dt(getattr(d, 'date', None))})
        return {'items': rows[:limit], 'has_more': len(rows) > limit, 'limit': limit, 'updated_at': tm._now()}


async def online_messages(name, dialog_id, before=0):
    async with connection(name) as client:
        # Only resolve dialogs actually available to the authorized account.
        async for d in client.iter_dialogs(limit=None):
            if int(d.id) != dialog_id: continue
            rows = []
            async for m in client.iter_messages(d.input_entity, limit=101, offset_id=before):
                row = tm._message_to_evidence(m)
                # No media download, raw TL capture, archive, OCR or cursor writes.
                rows.append(row)
            from .live_evidence import correspondence
            statuses = await asyncio.to_thread(correspondence,name,dialog_id,rows[:100])
            items = [{**{k:r.get(k) for k in ('id','date','out','sender_id','text','media','edit_date','reply_to_msg_id')},
                      'local':statuses[r['id']]} for r in reversed(rows[:100])]
            return {'items': items, 'has_more': len(rows) > 100,
                    'before': min((r['id'] for r in rows[:100]), default=0), 'updated_at': tm._now(),
                    'dialog': {'id': dialog_id, 'name': d.name or str(dialog_id)}}
        raise ValueError('当前账号没有找到该会话，请刷新会话列表')


async def remote_heads(name, ids):
    wanted = set(ids); heads = {}
    async with connection(name) as client:
        async for d in client.iter_dialogs(limit=None):
            if int(d.id) not in wanted: continue
            messages = await client.get_messages(d.input_entity, limit=1)
            heads[str(d.id)] = int(messages[0].id) if messages else 0
            if len(heads) == len(wanted): break
    if len(heads) != len(wanted): raise ValueError('部分选定会话已无法访问，请重新选择同步范围')
    return heads


def selection(ids, checkpoints, media):
    result = {k: False for k in tm._selection_defaults({}) if k.startswith('include_')}
    result.update(include_dialogs=True, include_messages=True, include_media_details=True,
                  include_album_groups=True, dialog_ids=ids, dialog_limit=0, msg_limit=500,
                  media_cap=0, media_types=['photo','video','voice','audio','document','sticker'] if media else [],
                  resume_from_cursor=True, update_cursors=False, sync_min_ids=checkpoints,
                  dialog_workers=1, media_workers=2, max_flood_wait_seconds=0)
    return result


class IncompleteBatch(ValueError):
    def __init__(self, message, result):
        super().__init__(message)
        self.result=result


def retry_delay(exc, attempt):
    if isinstance(exc,IncompleteBatch):
        result=exc.result
        problems=list(result.get('errors') or [])
        problems += [{'error_type':m.get('media_error_type'),'flood_wait_seconds':m.get('flood_wait_seconds'), 'storage_error':m.get('storage_error')}
                     for d in result.get('dialogs',[]) for m in d.get('messages',[]) if m.get('media_error')]
        if not problems or any(p.get('storage_error') for p in problems): return None
        delays=[p.get('flood_wait_seconds') for p in problems if p.get('flood_wait_seconds') is not None]
        if delays: return max(1,max(delays))
        if not all(p.get('error_type') in ('TimeoutError','ConnectionError','OSError','ServerError','RpcCallFailError','ConnectionResetError') for p in problems): return None
    else:
        delay=tm._flood_wait_seconds(exc)
        if delay is not None: return max(1,delay)
        if not isinstance(exc,(TimeoutError,ConnectionError,OSError)) or getattr(exc,'errno',None)==28: return None
    return (5,15,30)[min(attempt,2)]


class SyncManager:
    def __init__(self, root):
        self.path = Path(root) / 'tg-sync.json'
        self.lock = threading.RLock(); self.runs = {}; self.closing = False
        self.rows = tm._read_json(str(self.path), {})
        migrated = {}
        for ref, row in self.rows.items():
            try: entry = isolation.lookup(ref)
            except ValueError: continue
            if row.get('case_id') and row['case_id'] != entry['case_id']:
                raise ValueError('同步配置的案件归属异常')
            row.update(account_id=entry['account_id'], case_id=entry['case_id'])
            migrated[entry['account_id']] = row
        self.rows = migrated
        for row in self.rows.values():
            if row.get('state') in ('checking','downloading','waiting','stopping','retrying'):
                row.update(state='paused', message='程序已退出，同步已暂停；点击继续后从保存位置更新')
        if self.path.exists(): self.save()

    def save(self): tm._write_json_atomic(str(self.path), self.rows)

    def status(self, name):
        entry = isolation.lookup(name)
        name = entry['account_id']
        with self.lock:
            row = copy.deepcopy(self.rows.get(name, {'state': 'idle', 'dialog_ids': [], 'checkpoints': {}, 'media': False}))
        if row.get('job_id'):
            job = tm.get_job(row['job_id'])
            if job.get('account_id') != name: raise ValueError('同步任务不属于当前账号')
            row['progress'] = job.get('progress', {})
        return row

    def update(self, name, **values):
        name = isolation.lookup(name)['account_id']
        with self.lock:
            self.rows[name].update(values, updated_at=tm._now()); self.save()

    def start(self, name, payload):
        entry = account(name)
        name = entry['account_id']
        raw_ids = payload.get('dialog_ids', [])
        if not isinstance(raw_ids, list) or not 1 <= len(raw_ids) <= 20:
            raise ValueError('请选择 1–20 个会话进行增量更新')
        ids = list(dict.fromkeys(tm._dialog_id_int(v) for v in raw_ids))
        interval = tm._bounded_int(payload.get('interval'), 30, lo=10, hi=3600, field='interval')
        mode=str(payload.get('mode') or 'new')
        if mode not in ('new','history','media_retry'): raise ValueError('采集模式无效')
        retry_limit=tm._bounded_int(payload.get('retry_limit'),3,lo=0,hi=3,field='retry_limit')
        with self.lock:
            if self.closing: raise ValueError('程序正在退出')
            if name in self.runs and self.runs[name]['thread'].is_alive(): raise ValueError('该账号正在同步，请先暂停再调整范围')
            if tm._active_job_for_account(entry.get('account_id')): raise ValueError('该账号正在执行其他采集，请结束后再同步')
            previous = self.rows.get(name, {})
            checkpoints = dict(previous.get('checkpoints', {}))
            # Establish new-only baseline from files actually downloaded, never
            # from the legacy acquisition cursor (which may have filters).
            try: archived = tm.acquisition_data(name, include_messages=True, include_group_members=False)
            except FileNotFoundError: archived = {}
            for d in archived.get('dialogs', []):
                key = str(d['id'])
                if key not in checkpoints:
                    checkpoints[key] = max((int(m['id']) for m in d.get('messages', [])), default=0)
            for did in ids: checkpoints.setdefault(str(did), 0)
            reuse=previous.get('mode')==mode and previous.get('state') in ('error','paused') and previous.get('dialog_ids')==ids
            review_checkpoints=dict(previous.get('review_checkpoints',{})) if reuse else {str(d):0 for d in ids}
            review_heads=dict(previous.get('review_heads',{})) if reuse else {}
            from .tg_quality import needs_media
            media_pending={str(d['id']):[int(m['id']) for m in d.get('messages',[]) if needs_media(entry,m)]
                           for d in archived.get('dialogs',[]) if int(d['id']) in ids} if mode=='media_retry' else {}
            self.rows[name] = {**previous, 'state':'checking', 'dialog_ids':ids, 'interval':interval,
                               'account_id':name, 'case_id':entry['case_id'],
                               'continuous': bool(payload.get('continuous', False)) and mode=='new', 'media':mode=='media_retry' or bool(payload.get('media', False)),
                               'mode':mode,'retry_limit':retry_limit,'retry_attempt':0,
                               'review_checkpoints':review_checkpoints,'review_heads':review_heads,'media_pending':media_pending,
                               'local_heads':{str(d['id']):max((int(m['id']) for m in d.get('messages',[])),default=0) for d in archived.get('dialogs',[])},
                               'checkpoints':checkpoints, 'message':'正在检查新消息', 'error':'', 'job_id':'', 'next_at':0}
            stop = threading.Event()
            thread = threading.Thread(target=self.run, args=(name, stop), daemon=True)
            self.runs[name] = {'thread':thread, 'stop':stop}
            self.save(); thread.start()
        return self.status(name)

    def stop(self, name):
        name = isolation.lookup(name)['account_id']
        with self.lock:
            run = self.runs.get(name)
            if run and run['thread'].is_alive():
                run['stop'].set()
                job_id = self.rows[name].get('job_id')
                if job_id: tm.cancel_acquisition(job_id)
                self.update(name, state='stopping', message='正在停止，保留已封存批次')
        return self.status(name)

    def run(self, name, stop):
        attempt=0
        cfg={}
        try:
            while not stop.is_set():
                try:
                    cfg = self.status(name); mode=cfg.get('mode','new')
                    self.update(name,state='checking',message='正在核对会话范围与保存位置',next_at=0)
                    if shutil.disk_usage(isolation.root_for(account(name))).free<128*1024*1024:
                        raise ValueError('剩余空间不足 128 MB，已暂停；请释放空间后继续')
                    if mode=='media_retry':
                        pending=[did for did in cfg['dialog_ids'] if cfg['media_pending'].get(str(did))]
                        opts=selection(pending,{},True)
                        opts.update(review_mode=mode,message_ids={str(d):cfg['media_pending'][str(d)][:500] for d in pending})
                    else:
                        heads=cfg.get('review_heads',{}) if mode=='history' else {}
                        if not heads:
                            async def scheduled_heads():
                                from .task_scheduler import lease
                                async with lease(account(name), cancel=stop, kind='sync_check',
                                    on_wait=lambda reason:self.update(name,message=reason)):
                                    self.update(name,message='正在检查远端会话范围')
                                    return await asyncio.wait_for(remote_heads(name,cfg['dialog_ids']),timeout=45)
                            heads=asyncio.run(scheduled_heads())
                            if mode=='history':
                                heads={k:max(v,cfg.get('local_heads',{}).get(k,0)) for k,v in heads.items()}
                                self.update(name,review_heads=heads)
                        points=cfg['review_checkpoints'] if mode=='history' else cfg['checkpoints']
                        pending=[did for did in cfg['dialog_ids'] if heads[str(did)]>points.get(str(did),0)]
                        opts=selection(pending,{str(d):points.get(str(d),0) for d in pending},cfg['media'])
                        if mode=='history': opts.update(review_mode=mode,sync_max_ids={str(d):heads[str(d)] for d in pending})
                    if stop.is_set(): break
                    if not pending:
                        self.update(name,last_checked_at=tm._now(),message='本轮检查结束，范围与异常请查看批次核对报告',error='',retry_attempt=0)
                        attempt=0
                        if not cfg['continuous']: break
                        self.update(name,state='waiting',next_at=time.time()+cfg['interval'])
                        if stop.wait(cfg['interval']): break
                        continue
                    job=tm.start_acquisition(name,opts,managed_by='sync')
                    if job.get('duplicate_of'): raise ValueError('其他采集任务正在使用该账号，已暂停')
                    self.update(name,state='downloading',job_id=job['job_id'],message='正在保存独立封存批次')
                    while job.get('status') in ('queued','running'):
                        if stop.is_set(): tm.cancel_acquisition(job['job_id'])
                        stop.wait(.3) if not stop.is_set() else time.sleep(.3)
                        job=tm.get_job(job['job_id'])
                    if stop.is_set():
                        if job.get('acquisition_id'): self.update(name,last_acquisition_id=job['acquisition_id'])
                        break
                    result=(job.get('result') or {}).get('result') or {}
                    if not result and job.get('error_type'):
                        result={'errors':[{'error_type':job['error_type'],'error':job.get('error','')}]}
                    if job.get('status')!='done' or result.get('errors') or result.get('media',{}).get('errors'):
                        self.update(name,last_failed_acquisition_id=job.get('acquisition_id',''),last_acquisition_id=job.get('acquisition_id',''))
                        raise IncompleteBatch('本轮存在失败，未推进保存位置；请查看批次核对报告',result)
                    if set(pending)-{int(d['id']) for d in result.get('dialogs',[])}:
                        raise ValueError('部分指定会话未返回，未推进保存位置')
                    if mode=='media_retry':
                        for did,chunk in opts['message_ids'].items():
                            cfg['media_pending'][did]=[m for m in cfg['media_pending'][did] if m not in chunk]
                        self.update(name,media_pending=cfg['media_pending'])
                    else:
                        progressed=False
                        for d in result.get('dialogs',[]):
                            key=str(d['id']);last=max((int(m['id']) for m in d.get('messages',[])),default=0)
                            if mode=='history' and d.get('traversal',{}).get('range_exhausted'): last=heads[key]
                            if last>points.get(key,0): points[key]=last;progressed=True
                        if not progressed: raise ValueError('没有可推进的消息位置，请核对当前访问权限')
                        self.update(name,**{('review_checkpoints' if mode=='history' else 'checkpoints'):points})
                    attempt=0
                    self.update(name,last_saved_at=tm._now(),last_checked_at=tm._now(),last_acquisition_id=job.get('acquisition_id',''),job_id='',
                                batches=int(cfg.get('batches',0))+1,error='',retry_attempt=0)
                    if stop.wait(.5): break
                except Exception as exc:
                    if stop.is_set(): break
                    delay=retry_delay(exc,attempt)
                    if delay is None or attempt>=cfg.get('retry_limit',3): raise
                    attempt+=1
                    self.update(name,state='retrying',retry_attempt=attempt,next_at=time.time()+delay,
                        message=f'暂时失败，{delay} 秒后重试（{attempt}/{cfg.get("retry_limit",3)}）；未推进保存位置',error=str(exc))
                    if stop.wait(delay): break
            self.update(name, state='paused' if stop.is_set() else 'done', job_id='', next_at=0,
                        message='任务已暂停，已保存数据可离线查看' if stop.is_set() else '本轮任务结束；请在核对报告中确认范围和未取得项目')
        except Exception as exc:
            delay = tm._flood_wait_seconds(exc)
            message = f'Telegram 限流，请等待 {delay} 秒后重试' if delay is not None else str(exc) or '连接超时，请检查代理或网络'
            self.update(name, state='error', error=message, message=message, error_type=type(exc).__name__, last_failed_at=tm._now(), next_at=0)

    def shutdown(self):
        with self.lock:
            self.closing = True
            names = list(self.runs)
        for name in names: self.stop(name)
        for name in names: self.runs[name]['thread'].join(timeout=2)


def install(app, root):
    manager = SyncManager(root)
    app.state.tg_sync = manager
    gates = {}; cooldowns = {}

    async def live_call(name, callback):
        name = account(name)['account_id']
        gate = gates.setdefault(name, asyncio.Lock())
        if gate.locked(): raise HTTPException(409, '此账号正在刷新，请稍后重试')
        if cooldowns.get(name,0)>time.time(): raise HTTPException(429, f'Telegram 限流，请等待 {int(cooldowns[name]-time.time())+1} 秒后重试')
        async with gate:
            try: return await asyncio.wait_for(callback(), timeout=45)
            except Exception as exc:
                delay = tm._flood_wait_seconds(exc)
                if delay is not None:
                    cooldowns[name]=time.time()+delay
                    raise HTTPException(429, f'Telegram 限流，请等待 {delay} 秒后重试') from exc
                raise HTTPException(422, str(exc) or '连接超时，请检查网络或代理') from exc

    @app.get('/api/tg/live/{name}/dialogs')
    async def live_dialogs(name:str, limit:int=500):
        if limit not in (500,2000): raise HTTPException(422, '会话列表范围无效')
        return await live_call(name, lambda:online_dialogs(name,limit))

    @app.get('/api/tg/live/{name}/messages/{dialog_id}')
    async def live_messages(name:str, dialog_id:int, before:int=0):
        if before<0: raise HTTPException(422,'消息位置无效')
        return await live_call(name, lambda:online_messages(name,dialog_id,before))

    @app.get('/api/tg/sync/{name}')
    def sync_status(name:str): return manager.status(name)

    @app.post('/api/tg/sync/{name}')
    def sync_start(name:str, payload:dict=Body(...)): return manager.start(name,payload)

    @app.post('/api/tg/sync/{name}/stop')
    def sync_stop(name:str): return manager.stop(name)
    from .live_evidence import install as install_live_evidence
    install_live_evidence(app, live_call)
    return manager
