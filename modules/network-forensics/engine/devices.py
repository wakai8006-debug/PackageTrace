"""Explicit, bounded device operations; discovery never pairs, installs or resets ADB."""
import asyncio, base64, contextlib, dataclasses, hashlib, json, os, re, socket, time, uuid
from pathlib import Path, PurePosixPath
from storage import Store, utc, atomic_json

def plain(value):
    return json.loads(json.dumps(value,default=lambda x: dataclasses.asdict(x) if dataclasses.is_dataclass(x) else {'base64':base64.b64encode(x).decode()} if isinstance(x,bytes) else str(x),ensure_ascii=False))

async def lockdown(device,root,pair=False):
    from pymobiledevice3.lockdown import create_using_usbmux
    if not re.fullmatch(r'[A-Za-z0-9-]{6,80}',str(device)):raise ValueError('设备编号无效')
    cache=Path(root)/'pairing';cache.mkdir(exist_ok=True)
    return await asyncio.wait_for(create_using_usbmux(serial=device,autopair=pair,pair_timeout=15,pairing_records_cache_folder=cache),20)

def exact(sock,n):
    data=b''
    while len(data)<n:
        part=sock.recv(n-len(data))
        if not part:raise ConnectionError('ADB 连接已结束')
        data+=part
    return data

def adb_command(sock,command):
    raw=command.encode();sock.sendall(f'{len(raw):04x}'.encode()+raw)
    if exact(sock,4)!=b'OKAY':
        length=int(exact(sock,4),16);raise RuntimeError(exact(sock,min(length,65536)).decode(errors='replace'))

def adb_socket(device=None,service=None):
    port=int(os.environ.get('PACKAGETRACE_NETWORK_ADB_PORT','5037'))
    sock=socket.create_connection(('127.0.0.1',port),timeout=3)
    try:
        if device:
            if not re.fullmatch(r'[\w.:-]{1,128}',device):raise ValueError('ADB 设备编号无效')
            adb_command(sock,'host:transport:'+device)
        if service:adb_command(sock,service)
        return sock
    except BaseException:sock.close();raise

def adb_devices():
    with adb_socket(service='host:devices-l') as s:raw=exact(s,int(exact(s,4),16)).decode()
    result=[]
    for line in raw.splitlines():
        values=line.split()
        if len(values)>1:
            model=next((x.split(':',1)[1] for x in values[2:] if x.startswith('model:')),values[0])
            result.append({'id':values[0],'name':model,'state':values[1]})
    return result

def adb_read(device,service):
    with adb_socket(device,service) as s:
        parts=[];size=0
        while True:
            part=s.recv(65536)
            if not part:break
            size+=len(part)
            if size>4*1024*1024:raise ValueError('ADB 枚举结果过大')
            parts.append(part)
        return b''.join(parts)

def android_targets(device):
    from http.client import HTTPConnection
    listing=adb_read(device,'shell:cat /proc/net/unix').decode(errors='replace')
    sockets=set(re.findall(r'@([A-Za-z0-9_.-]*devtools_remote[A-Za-z0-9_.-]*)',listing));targets=[]
    for name in sorted(sockets):
        conn=HTTPConnection('localhost',timeout=3)
        try:
            conn.sock=adb_socket(device,'localabstract:'+name);conn.request('GET','/json/list')
            data=conn.getresponse().read(1024*1024)
            for page in json.loads(data):
                if page.get('webSocketDebuggerUrl'):
                    targets.append({'id':str(page['id']),'title':page.get('title',''),'url':page.get('url',''),'socket':name,'webSocketDebuggerUrl':page['webSocketDebuggerUrl'],'platform':'android'})
        except (OSError,ValueError):continue
        finally:conn.close()
    return targets

async def ios_targets(device,root):
    from pymobiledevice3.services.webinspector import WebinspectorService
    async with await lockdown(device,root) as ld:
        async with WebinspectorService(ld) as inspector:
            pages=await inspector.get_open_application_pages(2)
            return [{'id':str(v.page.id_),'appId':v.application.id_,'title':v.page.web_title,'url':v.page.web_url,'app':v.application.name,'platform':'ios'} for v in pages]

def discovery_error(channel,exc):
    kinds=[];cause=exc
    for _ in range(5):
        if cause is None:break
        kinds.append(type(cause).__name__);cause=cause.__cause__
    if channel=='ios' and any(k in kinds for k in ('ConnectionFailedToUsbmuxdError','ConnectionRefusedError','FileNotFoundError')):
        return '无法连接 Apple 设备服务。请确认 Apple 设备支持组件已安装并运行，再用 USB 连接和解锁 iPhone。'
    if isinstance(exc,(asyncio.TimeoutError,TimeoutError)):
        return {'ios':'Apple 设备服务响应超时，请检查驱动与 USB 连接后重试。','android':'ADB 响应超时，请检查连接；本工具不会重置已有 ADB 服务。','frida':'Frida 设备枚举超时，请检查调试组件。'}[channel]
    if channel=='android' and isinstance(exc,(ConnectionRefusedError,OSError)):
        return 'Android 连接服务暂不可用。请确认数据线、手机 USB 调试与授权，然后重试。'
    return str(exc).strip()[:160] or type(exc).__name__

async def discover(root):
    result={'ios':[],'android':[],'frida':[],'errors':[],'channels':{}}
    async def ios():
        from pymobiledevice3.usbmux import list_devices
        for d in await asyncio.wait_for(list_devices(),4):
            result['ios'].append({'id':d.serial,'name':'iPhone / iPad','connection':d.connection_type})
    def android():result['android']=adb_devices()
    def frida_devices():
        import frida
        result['frida']=[{'id':d.id,'name':d.name,'type':d.type} for d in frida.enumerate_devices()]
    async def attempt(channel,name,work):
        try:
            await work
            result['channels'][channel]={'state':'ready' if result[channel] else 'no_devices','count':len(result[channel]),'message':''}
        except Exception as ex:
            message=discovery_error(channel,ex)
            result['errors'].append(name+'：'+message)
            result['channels'][channel]={'state':'unavailable','count':0,'message':message,'errorType':type(ex).__name__}
    await asyncio.gather(attempt('ios','Apple 设备服务',ios()),attempt('android','ADB 连接',asyncio.to_thread(android)),attempt('frida','Frida',asyncio.to_thread(frida_devices)))
    return result

def device_path(value):
    text=str(value or '/')
    if '\\' in text or '\x00' in text or '..' in PurePosixPath(text).parts:raise ValueError('设备路径无效')
    return '/'+str(PurePosixPath(text)).lstrip('/')

WRITES={'pair','unpair','reboot','rename','uninstall','profile-remove','profile-install','file-write','file-remove','file-rename','mkdir','install','developer-reveal','developer-enable','mount','wireless-on','wireless-off','app-launch','app-kill','app-write','app-remove','crash-collect','crash-remove','rmdir'}
READS={'info','apps','profiles','files','crashes','developer','file-read','app-files','app-read','crash-read','pids','http-preflight','sandbox-apps','wireless-status','crash-view'}

async def device_operation(p,root):
    op=p.get('operation');device=p.get('device');target=str(p.get('target',''))
    if op not in WRITES|READS:raise ValueError('未知设备操作')
    if op in WRITES and p.get('confirmation')!=device:raise ValueError('请确认完整设备编号后再修改手机')
    if op.startswith('app-') and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{1,254}',str(p.get('bundle',''))):raise ValueError('请选择或填写有效应用 Bundle ID')
    operation_id=uuid.uuid4().hex;dest=Path(root)/'device-operations'/operation_id;dest.mkdir(parents=True)
    report={'id':operation_id,'device':device,'operation':op,'target':target,'bundle':str(p.get('bundle','')),'startedAt':utc(),'state':'running'};atomic_json(dest/'operation.json',report)
    def uploaded():
        # Upload identifiers are issued by this module, never arbitrary workstation paths.
        key=str(p.get('upload',''))
        if not re.fullmatch(r'[a-f0-9]{32}',key):raise ValueError('请先选择并上传文件')
        path=(Path(root)/'uploads'/key).resolve()
        if path.parent!=(Path(root)/'uploads').resolve() or not path.is_file():raise ValueError('上传文件不存在')
        return path
    def saved(data,name='device-file.bin'):
        path=dest/name;path.write_bytes(data)
        return {'file':name,'size':len(data),'sha256':hashlib.sha256(data).hexdigest(),'download':f'/api/network/device-files/{operation_id}/{name}'}
    try:
        async with await lockdown(device,root,pair=op=='pair') as ld:
            if op=='info':result=ld.short_info
            elif op=='pair':result={'paired':True}
            elif op=='http-preflight':
                from diagnostics import profile_status
                result=await profile_status(ld)
            elif op=='unpair':await ld.unpair();result={'unpaired':True}
            elif op=='rename':
                if not target.strip():raise ValueError('请输入设备名称')
                await ld.set_value(value=target[:80],key='DeviceName');result={'name':target[:80]}
            elif op=='wireless-status':result={'enabled':await ld.get_enable_wifi_connections()}
            elif op.startswith('wireless-'):
                await ld.set_enable_wifi_connections(op=='wireless-on')
                enabled=await ld.get_enable_wifi_connections()
                if enabled!=(op=='wireless-on'):raise ValueError('设备返回的无线连接状态与请求不一致')
                result={'enabled':enabled}
            elif op=='reboot':
                from pymobiledevice3.services.diagnostics import DiagnosticsService
                async with DiagnosticsService(ld) as svc:await svc.restart()
                result={'restartRequested':True}
            elif op in ('app-launch','app-kill'):
                from ios_setup import developer_provider
                from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
                from pymobiledevice3.services.dvt.instruments.process_control import ProcessControl
                async with developer_provider(ld,p) as (provider,transport):
                    async with DvtProvider(provider) as dvt:
                        async with ProcessControl(dvt) as svc:
                            app=str(p['bundle'])
                            if op=='app-launch':
                                pid=await svc.launch(app,kill_existing=False)
                                if not pid or int(pid)<=0:raise ValueError('设备未返回已启动进程')
                                result={'bundle':app,'pid':int(pid),'transport':transport}
                            else:
                                pid=await svc.process_identifier_for_bundle_identifier(app)
                                if not pid or int(pid)<=0:raise ValueError('所选 App 当前没有运行进程')
                                await svc.kill(int(pid));result={'bundle':app,'stoppedPid':int(pid),'transport':transport}
            elif op in ('apps','sandbox-apps','install','uninstall'):
                from pymobiledevice3.services.installation_proxy import InstallationProxyService
                async with InstallationProxyService(ld) as svc:
                    if op in ('apps','sandbox-apps'):
                        result=await svc.get_apps()
                        if op=='sandbox-apps':
                            result=[{'bundle':k,'name':v.get('CFBundleDisplayName') or v.get('CFBundleName') or k,'fileSharing':v.get('UIFileSharingEnabled') is True,'debuggable':(v.get('Entitlements') or {}).get('get-task-allow') is True,'access':'candidate'} for k,v in result.items() if v.get('UIFileSharingEnabled') is True or (v.get('Entitlements') or {}).get('get-task-allow') is True]
                    elif op=='uninstall':await svc.uninstall(target);result={'uninstalled':target}
                    else:await svc.install_from_local(uploaded());result={'installationRequested':True}
            elif op in ('profiles','profile-remove','profile-install'):
                from pymobiledevice3.services.mobile_config import MobileConfigService
                async with MobileConfigService(ld) as svc:
                    if op=='profiles':result=await svc.get_profile_list()
                    elif op=='profile-remove':await svc.remove_profile(target);result={'removed':target}
                    else:await svc.install_profile(uploaded().read_bytes());result={'installationRequested':True,'notice':'手机可能仍需要确认描述文件安装'}
            elif op in ('developer','mount'):
                from pymobiledevice3.services.mobile_image_mounter import MobileImageMounterService,auto_mount
                if op=='mount':
                    from ios_setup import developer_provider
                    async with developer_provider(ld,p) as (provider,transport):await auto_mount(provider)
                    result={'mountRequested':True,'transport':transport}
                else:
                    async with MobileImageMounterService(ld) as svc:result={'developerMode':await ld.get_developer_mode_status(),'images':await svc.copy_devices()}
            elif op in ('developer-reveal','developer-enable'):
                from pymobiledevice3.services.amfi import AmfiService
                async with AmfiService(ld) as svc:
                    if op=='developer-reveal':await svc.reveal_developer_mode_option_in_ui()
                    else:await svc.enable_developer_mode(enable_post_restart=False)
                result={'requested':op,'notice':'按手机提示完成操作；可能重启'}
            elif op=='pids':
                from pymobiledevice3.services.os_trace import OsTraceService
                async with OsTraceService(ld) as svc:result=await svc.get_pid_list()
            elif op in ('crashes','crash-read','crash-view','crash-collect','crash-remove'):
                from pymobiledevice3.services.crash_reports import CrashReportsManager
                async with CrashReportsManager(ld) as svc:
                    if op=='crashes':result=await svc.ls(device_path(target),depth=1)
                    elif op=='crash-collect':
                        await svc.flush();result={'collected':True,'files':await svc.ls('/',depth=1),'notice':'已整理手机待处理报告；选择报告可读取保存，未删除手机原件'}
                    elif op=='crash-remove':
                        path=device_path(target)
                        if path=='/':raise ValueError('请选择具体崩溃报告，不能删除根目录')
                        info=await svc.afc.stat(path)
                        if info.get('st_ifmt')!='S_IFREG':raise ValueError('请选择单个崩溃报告文件')
                        await svc.afc.rm_single(path);result={'removed':path}
                    else:
                        path=device_path(target);info=await svc.afc.stat(path)
                        if info.get('st_ifmt')!='S_IFREG' or int(info.get('st_size',0))>64*1024*1024:raise ValueError('请选择不超过 64 MiB 的报告文件')
                        data=await svc.afc.get_file_contents(path);result=saved(data)
                        if op=='crash-view':result.update(text=data[:1024*1024].decode('utf-8',errors='replace'),previewTruncated=len(data)>1024*1024)
            else:
                from pymobiledevice3.services.afc import AfcService
                from pymobiledevice3.services.house_arrest import HouseArrestService
                svc=await HouseArrestService.create(ld,str(p.get('bundle','')),documents_only=True) if op.startswith('app-') else AfcService(ld)
                async with svc:
                    path=device_path(target)
                    if op in ('files','app-files'):result=[{'name':n,'path':str(PurePosixPath(path)/n)} for n in await svc.listdir(path)]
                    elif op in ('file-read','app-read'):
                        info=await svc.stat(path)
                        if int(info.get('st_size',0))>64*1024*1024:raise ValueError('单文件读取上限 64 MiB')
                        result=saved(await svc.get_file_contents(path))
                    elif op in ('file-write','app-write'):
                        raw=uploaded().read_bytes();await svc.set_file_contents(path,raw)
                        info=await svc.stat(path)
                        if int(info.get('st_size',-1))!=len(raw):raise ValueError('写入后设备返回的文件大小不一致')
                        result={'written':path,'size':len(raw),'sourceSha256':hashlib.sha256(raw).hexdigest(),'verification':'device-size'}
                    elif op in ('file-remove','app-remove','rmdir'):
                        if path=='/':raise ValueError('不能删除根目录')
                        if op=='rmdir':
                            info=await svc.stat(path)
                            if info.get('st_ifmt')!='S_IFDIR' or await svc.listdir(path):raise ValueError('只允许删除已核对为空的目录')
                        await svc.rm_single(path);result={'removed':path}
                    elif op=='file-rename':await svc.rename(path,device_path(p.get('destination')));result={'renamed':path}
                    elif op=='mkdir':await svc.makedirs(path);result={'created':path}
        report.update(state='completed',completedAt=utc(),result=plain(result));atomic_json(dest/'operation.json',report)
        return report
    except BaseException as ex:
        report.update(state='failed',completedAt=utc(),error=str(ex));atomic_json(dest/'operation.json',report);raise

def operation(name,p,root):
    async def run():
        if name=='prepare-capture':
            from capture_preparation import prepare_capture
            return await asyncio.wait_for(prepare_capture(p,root),240)
        if name=='mobile-certificate':
            from mobile_certificate import mobile_certificate
            return await asyncio.wait_for(mobile_certificate(p,root),40)
        if name in ('ios-setup','ios-channel-check'):
            from ios_setup import inspect_setup,check_channel
            return await asyncio.wait_for((inspect_setup if name=='ios-setup' else check_channel)(p,root),50)
        if name=='devices':return await discover(root)
        if name=='processes':
            if p.get('platform')=='ios':
                from pymobiledevice3.services.os_trace import OsTraceService
                async with await lockdown(p['device'],root) as ld:
                    async with OsTraceService(ld) as svc:return normalize_processes(await svc.get_pid_list())
            import frida
            return [{'pid':v.pid,'name':v.name} for v in frida.get_device(p['device'],timeout=5).enumerate_processes(scope='minimal')]
        if name=='targets':
            if p.get('platform')=='android':return await asyncio.to_thread(android_targets,p['device'])
            if p.get('platform')=='ios':return await ios_targets(p['device'],root)
            raise ValueError('请选择 iOS 或 Android')
        if name=='device':return await device_operation(p,root)
        raise ValueError('未知接口')
    return asyncio.run(run())

def normalize_processes(response):
    payload=response.get('Payload')
    if not isinstance(payload,dict):raise ValueError('设备进程列表格式异常')
    result=[]
    for pid,metadata in payload.items():
        if str(pid).isdigit() and int(pid)>0 and isinstance(metadata,dict):
            result.append({'pid':int(pid),'name':str(metadata.get('ProcessName') or metadata.get('name') or pid)})
    return sorted(result,key=lambda p:(p['name'].casefold(),p['pid']))

def validate_process_filter(value):
    value=str(value or '').strip()
    if len(value)>256 or any(ord(c)<32 for c in value):raise ValueError('进程名称 / PID 无效')
    return value

def packet_matches(packet,value):
    return not value or value in (str(packet.pid),packet.comm)

def packet_summary(packet):
    import dpkt
    result={'pid':packet.pid,'process':packet.comm,'interface':packet.interface_name,'length':len(packet.data),'protocol':'unknown'}
    try:
        ip=dpkt.ethernet.Ethernet(packet.data).data
        if isinstance(ip,(dpkt.ip.IP,dpkt.ip6.IP6)):
            family=socket.AF_INET6 if isinstance(ip,dpkt.ip6.IP6) else socket.AF_INET
            result.update(source=socket.inet_ntop(family,ip.src),destination=socket.inet_ntop(family,ip.dst))
            data=ip.data;result['protocol']={6:'TCP',17:'UDP',1:'ICMP',58:'ICMPv6'}.get(ip.nxt if family==socket.AF_INET6 else ip.p,'other')
            if hasattr(data,'sport'):result.update(sourcePort=data.sport,destinationPort=data.dport)
    except (ValueError,dpkt.UnpackError):result['decodeError']='数据包未完整解析，原始字节保留'
    result['summary']=f"{result['process']} · {result['protocol']} {result.get('source','')} → {result.get('destination','')} · {result['length']} B"
    return result

async def until_stopped(c,work):
    task=asyncio.create_task(work);stop=asyncio.create_task(c.wait())
    try:
        done,_=await asyncio.wait([task,stop],return_when=asyncio.FIRST_COMPLETED)
        if task in done:
            await task
            if not c.stop.is_set():raise ConnectionError('设备数据通道已结束；已保存内容保留')
    finally:
        task.cancel();stop.cancel()
        with contextlib.suppress(asyncio.CancelledError):await task
        with contextlib.suppress(asyncio.CancelledError):await stop

async def capture_device(c):
    from capture import event
    if c.item['kind']=='inspector':
        from inspector import capture_inspector
        return await capture_inspector(c)
    if c.item['kind']=='diagnostics':
        from diagnostics import capture_diagnostics
        return await capture_diagnostics(c)
    async with await lockdown(c.config['device'],c.store.root) as ld:
        if c.item['kind']=='pcap':
            from pymobiledevice3.services.pcapd import PcapdService
            async with PcapdService(ld) as service:
                event('ready',connection={'device':c.config['device'],'format':'PCAPNG','decryption':False})
                async def packets():
                    async for p in service.watch():
                        with c.lock:
                            if not packet_matches(p,c.config.get('processFilter','')):continue
                            c.append({'type':'packet',**packet_summary(p)},p.data)
                        yield p
                with (c.folder/'originals'/'capture.pcapng').open('wb',buffering=0) as out:await until_stopped(c,service.write_to_pcap(out,packets()))
        else:
            from pymobiledevice3.services.os_trace import OsTraceService
            async with OsTraceService(ld) as service:
                event('ready',connection={'device':c.config['device'],'format':'OS trace logs','httpBodyGuaranteed':False})
                async def logs():
                    with (c.folder/'originals'/'diagnostics.jsonl').open('w',encoding='utf-8',buffering=1) as out:
                        async for item in service.syslog(pid=int(c.config.get('diagnosticPid') or -1)):
                            data=plain(item);out.write(json.dumps(data,ensure_ascii=False)+'\n')
                            c.append({'type':'diagnostic','summary':str(data.get('message',''))[:1000],'deviceEvent':data})
                await until_stopped(c,logs())
