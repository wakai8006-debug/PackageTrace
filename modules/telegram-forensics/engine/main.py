import os
from pathlib import Path
import sys
import time
import json
import ocr_runtime
from urllib.parse import urlparse
import local_secrets

from service_host import run


def factory(root, *, isolated=True, account_id=''):
    os.environ['PACKAGETRACE_TG_DATA'] = str(root)
    # Explicit per-module settings; never read server .env or account directories.
    settings_path = root / 'connection.dpapi'
    settings = local_secrets.read(settings_path)
    for key in ('TG_API_ID', 'TG_API_HASH', 'TG_PROXY'):
        if settings.get(key): os.environ[key] = str(settings[key])
    from apkfx.tg_service import app
    from apkfx import telegram_mgr as tm
    from apkfx import account_isolation as isolation
    # Migrate only working credentials; sealed acquisition files stay untouched.
    for account in tm.list_accounts():
        if account.get('source') == 'official_export': continue
        if account_id and account['account_id'] != account_id: continue
        entry = isolation.lookup(account['account_id'])
        try:
            isolation.migrate_credentials(entry)
        except Exception:
            # One damaged credential must not prevent access to other archives.
            entry['credential_error'] = '凭据保护迁移未完成，请检查账号存储位置或 Windows 用户权限'
            with tm._REGISTRY_LOCK:
                registry = tm._registry()
                registry[entry['name']] = entry
                tm._save_registry(registry)
    from fastapi import HTTPException, Body
    from apkfx.tg_workspace import install
    sync_root = isolation.root_for(isolation.lookup(account_id))/'state' if account_id else root
    if account_id:
        app.state.account_id = account_id
        os.environ['PACKAGETRACE_TG_ACCOUNT_ID'] = account_id
        target=sync_root/'tg-sync.json'
        if not target.exists():
            old=tm._read_json(str(root/'tg-sync.json'),{})
            entry=isolation.lookup(account_id)
            row=old.get(account_id) or old.get(entry['name'])
            if row: tm._write_json_atomic(str(target),{account_id:row})
    sync_manager = install(app, sync_root)
    pool = None
    if isolated and not account_id:
        from apkfx.account_processes import AccountProcesses
        from apkfx.evidence_signing import ensure_key
        ensure_key()  # Create once before any child signs a new batch.
        pool = AccountProcesses(root)
        app.state.account_pool = pool
        app.state.tg_sync = pool
    from apkfx.tg_quality import install as install_quality
    install_quality(app)
    from apkfx import message_index, event_retention
    message_index.install(app)
    retention=event_retention.install(app,parent=not account_id)
    from apkfx import folder_delivery
    delivery=folder_delivery.install(app,parent=not account_id)
    from apkfx.task_center import install as install_tasks
    install_tasks(app)
    official_imports = None
    if not account_id:
        from apkfx.official_exports import install as install_official_exports
        official_imports = install_official_exports(app, root)
    from apkfx.account_routes import install as install_account_routes
    install_account_routes(app)
    if not account_id:
        from apkfx.storage_manager import install as install_storage
        install_storage(app)

    @app.get('/api/local/connection')
    def connection():
        current=local_secrets.read(settings_path)
        ocr=ocr_runtime.status()
        return {'apiId':current.get('TG_API_ID',''),'hasApiHash':bool(current.get('TG_API_HASH')),'proxy':current.get('TG_PROXY',''),'ocrAvailable':ocr['available'],'ocr':ocr,'dataRoot':str(root)}

    @app.post('/api/local/connection')
    def save_connection(payload:dict=Body(...)):
        if retention and retention.busy():raise HTTPException(409,'请先暂停持续留存，再修改连接配置')
        if (pool.busy() if pool else (any(j.get('status') in ('running','queued') for j in tm.job_list()) or any(r['thread'].is_alive() for r in sync_manager.runs.values()))): raise HTTPException(409,'请先停止采集或增量同步，再修改连接配置')
        current=local_secrets.read(settings_path)
        api_id=str(payload.get('apiId','')).strip();api_hash=str(payload.get('apiHash','')).strip();proxy=str(payload.get('proxy','')).strip()
        if api_id and (not api_id.isdecimal() or int(api_id)<=0): raise ValueError('API ID 需为正整数')
        if api_hash and (len(api_hash)!=32 or any(c not in '0123456789abcdefABCDEF' for c in api_hash)): raise ValueError('API Hash 需为 32 位十六进制')
        if api_id:
            if not api_hash and not current.get('TG_API_HASH'): raise ValueError('自定义 API ID 需要同时填写 API Hash')
            current['TG_API_ID']=int(api_id)
            if api_hash:current['TG_API_HASH']=api_hash
        else:
            current.pop('TG_API_ID',None);current.pop('TG_API_HASH',None)
        if proxy:
            address=urlparse(proxy)
            if address.scheme not in ('socks5','socks4','http') or not address.hostname or not address.port: raise ValueError('代理格式应为 socks5://127.0.0.1:端口 或 http://主机:端口')
        current['TG_PROXY']=proxy
        local_secrets.write(settings_path,current)
        for key in ('TG_API_ID','TG_API_HASH','TG_PROXY'):
            os.environ.pop(key,None)
            if current.get(key):os.environ[key]=str(current[key])
        return connection()

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({'detail': str(exc)}, status_code=422)

    # Server-only helpers are not dependencies of local collection. Make optional
    # actions explicit rather than silently falling back to the old deployment.
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, 'path', '') not in ('/api/tg/dump-authkey', '/api/tg/qr/device')]

    def shutdown():
        if official_imports: official_imports.shutdown()
        if retention:retention.shutdown()
        message_index.shutdown()
        if delivery: delivery.shutdown()
        if pool:
            pool.shutdown()
            return
        sync_manager.shutdown()
        for row in tm.job_list():
            if row.get('status') not in ('done', 'error', 'cancelled', 'missing'):
                tm.cancel_acquisition(row['job_id'])
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if all(r.get('status') in ('done','error','cancelled','missing') for r in tm.job_list()): break
            time.sleep(.1)
    return app, shutdown


if __name__ == '__main__':
    base = Path(sys.executable).parent.parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent
    if len(sys.argv)==4 and sys.argv[1]=='--account-worker':
        module_root=Path(sys.argv[2]).resolve(); account_id=sys.argv[3]
        os.environ['PACKAGETRACE_TG_DATA']=str(module_root)
        os.environ['PACKAGETRACE_TG_ACCOUNT_ID']=account_id
        run(lambda _:factory(module_root,account_id=account_id), 'telegram.forensics.account', str(base/'ui'))
    else:
        run(factory, 'telegram.forensics', str(base / 'ui'))
