from pathlib import Path
import sys
import os
import faulthandler

# Keep native capture failures diagnosable in the packaged worker as well.
if sys.stderr is not None:
    faulthandler.enable()

from fastapi import FastAPI, Body, HTTPException
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse
from service_host import run
from mobile import Engine, module_directory
from mirror import Mirror
from chat_sessions import ChatSessions


def open_chat_folder(chats, key):
    folder = chats.path(key).resolve()
    if folder.parent != chats.root.resolve():
        raise HTTPException(403, '会话存储路径超出本模块目录')
    if not folder.is_dir() or not (folder / 'session.json').is_file():
        raise HTTPException(404, '该会话的存储文件夹已不存在，可能已被移动或删除。')
    chats.get(key)
    try:
        os.startfile(str(folder), 'open')
    except OSError as exc:
        raise HTTPException(500, f'无法打开文件夹，请在资源管理器中打开：{folder}') from exc
    return {'opened': True, 'path': str(folder)}


def factory(root):
    engine=Engine(root)
    mirror=Mirror(engine,module_directory()/'tools')
    chats=ChatSessions(engine)
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    @app.exception_handler(ValueError)
    async def invalid(request,exc): return JSONResponse({'detail':str(exc)},status_code=422)
    @app.exception_handler(FileNotFoundError)
    async def missing(request,exc): return JSONResponse({'detail':'文件、ADB 或任务不存在'},status_code=404)
    @app.get('/api/mobile/status')
    def status(): return {'adbPath':engine.adb.binary or '', 'dataRoot':str(root), 'platform':'multi-source','settings':engine.settings()}
    @app.post('/api/mobile/settings')
    def settings(payload:dict=Body(...)): mirror.save_settings(payload.get('adbPath','')); return status()
    @app.get('/api/mobile/mirror')
    def mirror_status(): return mirror.status()
    @app.post('/api/mobile/mirror')
    def mirror_start(payload:dict=Body(...)): return mirror.start(payload)
    @app.post('/api/mobile/mirror/{session_id}/stop')
    def mirror_stop(session_id:str): return mirror.stop(session_id)
    @app.post('/api/mobile/mirror/{session_id}/control')
    def mirror_control(session_id:str,payload:dict=Body(...)): return mirror.control(session_id,payload)
    @app.post('/api/mobile/mirror/{session_id}/mode')
    def mirror_mode(session_id:str,payload:dict=Body(...)): return mirror.mode(session_id,payload.get('readOnly'))
    @app.get('/api/mobile/mirror/{session_id}/stream')
    def mirror_stream(session_id:str):
        session=mirror.get(session_id); session.claim()
        return StreamingResponse(session.stream(),media_type='application/octet-stream',headers={'X-Accel-Buffering':'no'})
    @app.get('/api/mobile/devices')
    def devices():
        with engine.lock:
            idle = not chats.active() and not any(t.is_alive() for t in engine.threads.values()) and (not mirror.session or mirror.session.cleaned.is_set())
            return engine.sources.enumerate(refresh_routes=idle)
    @app.get('/api/mobile/sources/windows')
    def windows(): return engine.sources.candidates()
    @app.get('/api/mobile/device-identity')
    def identity(serial:str): return engine.sources.identity(serial)
    @app.post('/api/mobile/sources/preview')
    def window_preview(payload:dict=Body(...)): return engine.sources.preview(payload.get('token'))
    @app.post('/api/mobile/sources/window')
    def window_source(payload:dict=Body(...)): return engine.sources.register(payload)
    @app.get('/api/mobile/apps')
    def apps(serial:str,system:bool=False): return engine.apps(serial,system)
    @app.post('/api/mobile/uninstall')
    def uninstall(payload:dict=Body(...)): return engine.uninstall(payload.get('serial',''),payload.get('package',''),payload.get('confirmation',''))
    @app.get('/api/mobile/jobs')
    def jobs(): return engine.jobs()
    @app.get('/api/mobile/chats')
    def chat_list(): return chats.listing()
    @app.post('/api/mobile/chats')
    def chat_start(payload:dict=Body(...)): return chats.start(payload)
    @app.get('/api/mobile/chats/{key}')
    def chat_get(key:str): return chats.linked(key)
    @app.post('/api/mobile/chats/{key}/open-folder')
    def chat_open_folder(key:str): return open_chat_folder(chats,key)
    @app.post('/api/mobile/chats/{key}/delete')
    def chat_delete(key:str,payload:dict=Body(...)): return chats.delete(key,payload.get('confirmation'))
    @app.post('/api/mobile/chats/{key}/command')
    def chat_command(key:str,payload:dict=Body(...)): return chats.command(key,payload)
    @app.get('/api/mobile/chats/{key}/export')
    def chat_export(key:str): return FileResponse(chats.export(key),filename=f'chat-{key[:8]}.zip',media_type='application/zip')
    @app.get('/api/mobile/chat-file/{key}/{relative:path}')
    def chat_file(key:str,relative:str):
        folder=chats.path(key).resolve();target=(folder/relative).resolve()
        if not target.is_relative_to(folder/'originals') or target.suffix.lower() not in ('.png','.mp4'): raise HTTPException(403,'路径越界')
        return FileResponse(target)
    @app.post('/api/mobile/jobs')
    def start(payload:dict=Body(...)): return mirror.start_job(payload)
    @app.get('/api/mobile/jobs/{job_id}')
    def job(job_id:str): return engine.job(job_id)
    @app.post('/api/mobile/jobs/{job_id}/stop')
    def stop(job_id:str): return engine.stop(job_id)
    @app.get('/api/mobile/jobs/{job_id}/export')
    def export(job_id:str): return FileResponse(engine.export(job_id),filename=f'mobile-{job_id[:8]}.zip',media_type='application/zip')
    @app.get('/api/mobile/file/{job_id}/{relative:path}')
    def file(job_id:str,relative:str):
        folder=engine.path(job_id).resolve(); target=(folder/relative).resolve()
        if not target.is_relative_to(folder) or target==folder: raise HTTPException(403,'路径越界')
        return FileResponse(target)
    def shutdown():
        try:
            chats.shutdown()
            mirror.shutdown(wait=False)
            engine.shutdown()
            mirror.shutdown(wait=True)
        finally:
            engine.adb.close()
    return app,shutdown


if __name__=='__main__':
    base=Path(sys.executable).parent.parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent.parent
    run(factory,'mobile.forensics',str(base/'ui'))
