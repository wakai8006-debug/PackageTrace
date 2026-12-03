from pathlib import Path
import json
import os
import subprocess
import sys

def factory(root):
    from fastapi import FastAPI,Body,HTTPException,Request
    from fastapi.responses import JSONResponse,FileResponse,Response
    from engine import Engine
    import authority
    engine=Engine(root);store=engine.store
    import threading
    phone_locks={}
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    @app.exception_handler(ValueError)
    async def invalid(request,exc):return JSONResponse({'detail':str(exc)},status_code=422)
    @app.exception_handler(FileNotFoundError)
    async def missing(request,exc):return JSONResponse({'detail':'文件或任务不存在'},status_code=404)
    @app.exception_handler(subprocess.TimeoutExpired)
    async def timeout(request,exc):return JSONResponse({'detail':'设备接口等待超时；请检查驱动、授权或目标进程后重试。'},status_code=504)
    @app.exception_handler(RuntimeError)
    async def runtime_error(request,exc):return JSONResponse({'detail':str(exc)},status_code=503)
    @app.get('/api/network/status')
    def status():return engine.status()
    @app.post('/api/network/open-help')
    def open_help(payload:dict=Body(...)):
        from ios_setup import APPLE_SUPPORT,PROFILE_PAGE
        links={'apple':APPLE_SUPPORT,'profile':PROFILE_PAGE}
        if payload.get('topic') not in links:raise ValueError('未知帮助主题')
        import webbrowser
        opened=webbrowser.open(links[payload['topic']])
        if not opened:raise ValueError('无法启动默认浏览器，请从帮助说明复制官方地址')
        return {'opened':True}
    @app.post('/api/network/system-proxy')
    def system_proxy(payload:dict=Body(...)):
        import system_proxy
        if payload.get('action')=='restore':return system_proxy.restore(root)
        key=str(payload.get('session',''));item=store.get(key)
        if payload.get('action')!='apply' or item['kind']!='proxy' or item['state']!='running':raise ValueError('请先启动代理采集任务')
        result=system_proxy.apply(root,key,item['config']['port']);store.audit(key,'system_proxy.apply',{'port':item['config']['port']});return result
    @app.get('/api/network/scripts')
    def scripts():
        folder=Path(root)/'scripts';folder.mkdir(exist_ok=True)
        return [{'id':p.stem,'name':json.loads(p.read_text('utf-8'))['name']} for p in folder.glob('*.json')]
    @app.get('/api/network/script-template')
    def script_template():
        from proxy_core import DEFAULT_SCRIPT
        return {'script':DEFAULT_SCRIPT,'format':'sniffmaster'}
    @app.post('/api/network/proxy-config/validate')
    def validate_proxy_config(payload:dict=Body(...)):
        from proxy_core import ProxyCore
        core=ProxyCore(payload)
        try:return {'config':core.config,'engine':'go/goja'}
        finally:core.close()
    @app.post('/api/network/scripts')
    def save_script(payload:dict=Body(...)):
        import uuid
        from storage import atomic_json
        name=str(payload.get('name','')).strip()[:80];script=str(payload.get('script',''))
        if not name or len(script)>65536:raise ValueError('请填写名称，脚本上限 64 KiB')
        format=payload.get('format','packagetrace')
        if format not in ('sniffmaster','packagetrace'):raise ValueError('脚本格式无效')
        key=uuid.uuid4().hex;atomic_json(Path(root)/'scripts'/f'{key}.json',{'name':name,'script':script,'format':format});return {'id':key}
    @app.get('/api/network/scripts/{key}')
    def script(key:str):
        import re
        if not re.fullmatch(r'[a-f0-9]{32}',key):raise ValueError('脚本编号无效')
        return json.loads((Path(root)/'scripts'/f'{key}.json').read_text('utf-8'))
    @app.get('/api/network/devices')
    def devices():return engine.operation('devices')
    @app.get('/api/network/device-watch')
    def device_watch(after:int=-1):return engine.device_watch.snapshot(after,9)
    @app.post('/api/network/ios-setup')
    def ios_setup(payload:dict=Body(...)):return engine.operation('ios-setup',payload,timeout=60)
    @app.post('/api/network/prepare-capture')
    def prepare_capture(payload:dict=Body(...)):
        device=str(payload.get('device',''))
        with engine.lock:
            if any(store.get(k)['config'].get('device')==device for k in engine.running):
                raise ValueError('此设备正在采集，请先结束该设备的任务')
            lock=phone_locks.setdefault(('ios',device),threading.Lock())
        if not lock.acquire(blocking=False):raise ValueError('正在准备此设备，请等待当前操作完成')
        try:return engine.operation('prepare-capture',payload,timeout=250)
        finally:lock.release()
    @app.post('/api/network/diagnostic-profile')
    def diagnostic_profile(payload:dict=Body(...)):
        from capture_preparation import cache_profile
        with engine.lock:return cache_profile(root,payload.get('upload'))
    @app.post('/api/network/ios-channel-check')
    def ios_channel(payload:dict=Body(...)):
        if any(store.get(k)['config'].get('device')==payload.get('device') for k in engine.running):raise ValueError('此设备正在采集，请结束后再测试通道')
        return engine.operation('ios-channel-check',payload,timeout=60)
    @app.get('/api/network/processes')
    def processes(device:str,platform:str='frida'):
        if platform not in ('frida','ios'):raise ValueError('未知进程来源')
        return engine.operation('processes',{'device':device,'platform':platform})
    @app.get('/api/network/targets')
    def targets(device:str,platform:str):return engine.operation('targets',{'device':device,'platform':platform})
    @app.get('/api/network/sessions')
    def sessions():return store.list()
    @app.post('/api/network/sessions')
    def start(payload:dict=Body(...)):return engine.start(payload)
    @app.get('/api/network/sessions/{key}')
    def get(key:str):return store.get(key)
    @app.post('/api/network/sessions/{key}/stop')
    def stop(key:str):return engine.stop(key)
    @app.post('/api/network/sessions/{key}/inspector')
    def inspector(key:str,payload:dict=Body(...)):return engine.inspector_command(key,payload)
    @app.post('/api/network/sessions/{key}/inspector-wire')
    def inspector_wire(key:str,payload:dict=Body(...)):
        return engine.capture_command(key,{'params':payload},'inspector-wire')
    @app.get('/api/network/sessions/{key}/inspector-feed')
    def inspector_feed(key:str,channel:str,after:int=0):
        from inspector_bridge import feed
        return feed(store,key,channel,after)
    @app.post('/api/network/sessions/{key}/inspector-export')
    def inspector_export(key:str,payload:dict=Body(...)):
        from inspector_bridge import save_export
        return save_export(store,key,payload)
    @app.post('/api/network/sessions/{key}/pcap-filter')
    def pcap_filter(key:str,payload:dict=Body(...)):
        from devices import validate_process_filter
        value=validate_process_filter(payload.get('process'))
        return engine.capture_command(key,{'params':{'process':value}},'pcap-filter')
    @app.post('/api/network/sessions/{key}/proxy-config')
    def proxy_config(key:str,payload:dict=Body(...)):
        fields={'captureFilter','script','scriptFormat','scriptEnabled','scriptUrlFilter'}
        if set(payload)-fields:raise ValueError('运行中仅支持调整采集过滤和脚本')
        return engine.capture_command(key,{'params':payload},'proxy-config')
    @app.get('/api/network/sessions/{key}/inspector-network')
    def inspector_network(key:str,offset:int=0,limit:int=100):
        from inspector_view import network
        return network(store,key,offset,limit)
    @app.get('/api/network/sessions/{key}/records')
    def records(key:str,q:str='',offset:int=0,limit:int=100,all:bool=False,type:str='',method:str='',status:str='',pid:str='',group:str='',sort:str='id',direction:str='desc',event:str='',compact:bool=False,url:str='',urlExact:str='',contentType:str='',protocol:str='',source:str='',destination:str='',context:str='',flowDirection:str='',advanced:str=''):
        return store.records(key,q,offset,limit,all,type=type,method=method,status=status,pid=pid,group=group,sort=sort,direction=direction,event=event,compact=compact,url=url,urlExact=urlExact,contentType=contentType,protocol=protocol,source=source,destination=destination,context=context,flowDirection=flowDirection,advanced=advanced)
    @app.get('/api/network/sessions/{key}/records/{record_id}')
    def record(key:str,record_id:int):return store.record(key,record_id)
    @app.get('/api/network/sessions/{key}/groups')
    def groups(key:str):return store.groups(key)
    @app.get('/api/network/sessions/{key}/url-tree')
    def url_tree(key:str):return store.url_tree(key)
    @app.post('/api/network/sessions/{key}/clear-view')
    def clear_view(key:str):return store.clear_view(key)
    @app.post('/api/network/sessions/{key}/restore-view')
    def restore_view(key:str):return store.restore_view(key)
    @app.post('/api/network/sessions/{key}/delete')
    def delete(key:str,payload:dict=Body(...)):
        if key in engine.running:raise ValueError('采集进程仍在结束，请稍后再试')
        return store.delete(key,payload.get('confirmation'))
    @app.get('/api/network/sessions/{key}/body/{record_id}')
    def body(key:str,record_id:int,side:str='response'):
        from record_view import body_bytes
        record=store.record(key,record_id)['data']
        if side not in ('request','response'):raise ValueError('请选择请求或响应')
        if record.get('bodyFile'):return FileResponse(store.file(key,record['bodyFile']),filename=f'body-{record_id}.bin',media_type='application/octet-stream')
        raw=body_bytes(record,side)
        from fastapi.responses import Response
        return Response(raw,media_type='application/octet-stream',headers={'Content-Disposition':f'attachment; filename="body-{record_id}.bin"'})
    @app.get('/api/network/sessions/{key}/body-view/{record_id}')
    def body_view(key:str,record_id:int,side:str='response',offset:int=0,limit:int=65536):
        import base64
        from record_view import body_bytes
        if side not in ('request','response') or offset<0:raise ValueError('正文预览参数无效')
        limit=max(1,min(limit,262144));record=store.record(key,record_id)['data']
        if record.get('bodyFile'):
            path=store.file(key,record['bodyFile']);total=path.stat().st_size
            with path.open('rb') as stream:stream.seek(offset);chunk=stream.read(limit)
        else:
            raw=body_bytes(record,side);total=len(raw);chunk=raw[offset:offset+limit]
        return {'offset':offset,'total':total,'length':len(chunk),'base64':base64.b64encode(chunk).decode(),'hasMore':offset+len(chunk)<total}
    @app.post('/api/network/sessions/{key}/exclude')
    def exclude(key:str,payload:dict=Body(...)):return store.exclude(key,payload.get('ids',[]))
    @app.post('/api/network/sessions/{key}/rename')
    def rename(key:str,payload:dict=Body(...)):
        name=str(payload.get('name','')).strip()[:120]
        if not name:raise ValueError('请输入任务名称')
        old=store.get(key)['name'];store.audit(key,'session.rename',{'before':old,'after':name});return store.save(key,name=name)
    @app.post('/api/network/sessions/{key}/open-folder')
    def folder(key:str):
        store.get(key);path=store.folder(key);os.startfile(str(path));return {'path':str(path)}
    @app.get('/api/network/sessions/{key}/files')
    def files(key:str):
        store.get(key);folder=store.folder(key)
        return [{'path':p.relative_to(folder).as_posix(),'size':p.stat().st_size} for sub in ['originals','exports'] for p in (folder/sub).rglob('*') if p.is_file()]
    @app.get('/api/network/sessions/{key}/file/{relative:path}')
    def file(key:str,relative:str):
        if not Path(relative).parts or Path(relative).parts[0] not in ('originals','exports'):raise HTTPException(403,'仅允许读取本任务采集结果')
        path=store.file(key,relative);return FileResponse(path,filename=path.name,media_type='application/octet-stream')
    @app.get('/api/network/sessions/{key}/export/{format}')
    def export(key:str,format:str):
        if store.get(key)['state'] in ('starting','running','stopping'):raise ValueError('请先结束采集，确保文件已完整落盘。')
        if format=='har':path=store.export_har(key)
        elif format=='jsonl':path=store.export_json(key)
        elif format=='json':path=store.export_array(key)
        elif format=='pcapng':path=store.file(key,'originals/capture.pcapng')
        elif format=='manifest':store.manifest(key);path=store.folder(key)/'manifest.json'
        else:raise ValueError('请选择 HAR、JSONL 或校验清单')
        return FileResponse(path,filename=path.name,media_type='application/octet-stream')
    @app.post('/api/network/certificate')
    def prepare_ca():
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        with engine.lock:path=authority.ensure(root)
        cert=x509.load_pem_x509_certificate(path.read_bytes())
        return {'subject':cert.subject.rfc4514_string(),'sha256':cert.fingerprint(hashes.SHA256()).hex(),'installed':False,'download':'/api/network/certificate'}
    @app.get('/api/network/certificate')
    def certificate():
        with engine.lock:path=authority.ensure(root)
        return FileResponse(path,filename='PackageTrace-Capture-CA.pem',media_type='application/x-pem-file')
    @app.get('/api/network/certificate/{format}')
    def certificate_format(format:str):
        if format not in ('cer','mobileconfig'):raise ValueError('未知证书格式')
        from mobile_certificate import certificate_material
        with engine.lock:meta,der,profile=certificate_material(root)
        return Response(der if format=='cer' else profile,media_type='application/pkix-cert' if format=='cer' else 'application/x-apple-aspen-config',headers={'Content-Disposition':f'attachment; filename="PackageTrace-CA.{format}"'})
    @app.post('/api/network/mobile-certificate')
    def mobile_ca(payload:dict=Body(...)):
        with engine.lock:
            authority.ensure(root)
            lock=phone_locks.setdefault((str(payload.get('platform')),str(payload.get('device'))),threading.Lock())
        if not lock.acquire(blocking=False):raise ValueError('正在处理所选手机的证书，请等待当前操作完成')
        try:return engine.operation('mobile-certificate',payload,timeout=45)
        finally:lock.release()
    @app.get('/api/network/connection-info')
    def connection_info():
        import psutil,socket
        stats=psutil.net_if_stats();addresses=[]
        for name,items in psutil.net_if_addrs().items():
            if not stats.get(name) or not stats[name].isup:continue
            for addr in items:
                if addr.family==socket.AF_INET and not addr.address.startswith(('127.','169.254.')):
                    addresses.append({'name':name,'ip':addr.address})
        return {'addresses':addresses}
    @app.post('/api/network/device-operation')
    def operation(payload:dict=Body(...)):
        # The provider owns the allowlist, input validation and device-write confirmations.
        return engine.operation('device',payload,timeout=240 if payload.get('operation') in ('install','mount','app-launch','app-kill','crash-collect') else 45)
    @app.post('/api/network/upload')
    async def upload(request:Request):
        import uuid
        key=uuid.uuid4().hex;folder=Path(root)/'uploads';folder.mkdir(exist_ok=True);path=folder/key;size=0
        try:
            with path.open('xb') as out:
                async for chunk in request.stream():
                    size+=len(chunk)
                    if size>256*1024*1024:raise HTTPException(413,'上传文件上限 256 MiB')
                    out.write(chunk)
        except BaseException:path.unlink(missing_ok=True);raise
        return {'upload':key,'size':size}
    @app.get('/api/network/device-files/{key}/{name}')
    def device_file(key:str,name:str):
        import re
        if not re.fullmatch(r'[a-f0-9]{32}',key) or name!='device-file.bin':raise ValueError('文件编号无效')
        folder=(Path(root)/'device-operations').resolve();path=(folder/key/name).resolve()
        if not path.is_relative_to(folder) or not path.is_file():raise FileNotFoundError()
        return FileResponse(path,filename=name,media_type='application/octet-stream')
    return app,engine.shutdown

if __name__=='__main__':
    # PyInstaller on Windows does not reliably inherit PYTHONUTF8 for redirected
    # streams. The host protocol and every child operation use UTF-8 explicitly.
    for stream in (sys.stdin,sys.stdout,sys.stderr):
        if stream is not None and hasattr(stream,'reconfigure'):
            stream.reconfigure(encoding='utf-8',errors='strict')
    if '--capture' in sys.argv:
        from capture import main
        sys.exit(main(json.loads(sys.stdin.readline())))
    if '--operation' in sys.argv:
        from devices import operation
        try:
            config=json.load(sys.stdin);result=operation(sys.argv[sys.argv.index('--operation')+1],config['payload'],Path(config['root']))
            print(json.dumps({'ok':True,'result':result},ensure_ascii=False,default=str))
        except Exception as ex:print(json.dumps({'ok':False,'error':f'{type(ex).__name__}: {ex}'},ensure_ascii=False))
        sys.exit(0)
    from service_host import run
    base=Path(sys.executable).parent.parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent.parent
    run(factory,'network.forensics',str(base/'ui'))
