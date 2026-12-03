"""Local inspector protocol adapter. Remote page code never executes in the module UI."""
import asyncio, contextlib, json, queue, re
from urllib.parse import urlsplit
from devices import lockdown,android_targets,adb_socket,until_stopped
from capture import event

async def command_loop(c,send):
    while not c.stop.is_set():
        try:cmd=c.commands.get_nowait()
        except queue.Empty:await asyncio.sleep(.08);continue
        try:
            method=cmd['method'];params=cmd.get('params',{})
            if not re.fullmatch(r'(Network|Console|Runtime|DOM|CSS|Debugger|Page|Profiler|Heap|Log)\.[A-Za-z][A-Za-z0-9]*',method):raise ValueError('不支持的检查器命令域')
            result=await asyncio.wait_for(send(method,params),10)
            c.append({'type':'inspector-command','summary':method,'params':params,'response':result})
            event('command-result',requestId=cmd['requestId'],result=result)
        except Exception as ex:event('command-result',requestId=cmd['requestId'],error=str(ex))

def received(c,value):
    if 'method' in value:c.append({'type':'inspector-event','summary':value['method'],'event':value})

async def activate(c,send):
    for method in ['Network.enable','Runtime.enable','Console.enable','DOM.enable','Page.enable','Debugger.enable']:
        try:
            result=await asyncio.wait_for(send(method,{}),6)
            if isinstance(result,dict) and result.get('error'):raise ValueError(str(result['error']))
        except Exception as ex:c.append({'type':'capability-error','summary':method,'error':str(ex)})
    event('ready',connection={'device':c.config['device'],'platform':c.config['platform'],'page':c.config['target'].get('title',''),'format':'Inspector protocol'})

async def capture_inspector(c):
    if c.config['platform']=='android':
        from websockets.asyncio.client import connect
        targets=await asyncio.to_thread(android_targets,c.config['device']);requested=c.config['target']
        target=next((t for t in targets if t['id']==str(requested.get('id')) and t['socket']==requested.get('socket')),None)
        if not target:raise ValueError('目标页面已关闭或不再允许检查，请重新读取页面')
        url=urlsplit(target['webSocketDebuggerUrl'])
        if url.scheme!='ws' or not url.path.startswith('/devtools/'):raise ValueError('设备返回了无效调试地址')
        sock=await asyncio.to_thread(adb_socket,c.config['device'],'localabstract:'+target['socket'])
        pending={};counter=0
        try:
            async with connect('ws://localhost'+url.path,sock=sock,proxy=None,open_timeout=8,max_size=16*1024*1024) as ws:
                async def send(method,params):
                    nonlocal counter
                    counter+=1;key=counter;future=asyncio.get_running_loop().create_future();pending[key]=future
                    try:await ws.send(json.dumps({'id':key,'method':method,'params':params}));return await future
                    finally:pending.pop(key,None)
                async def receive():
                    try:
                        async for raw in ws:
                            msg=json.loads(raw);future=pending.get(msg.get('id'))
                            if future and not future.done():future.set_result(msg)
                            else:received(c,msg)
                    finally:
                        for future in pending.values():
                            if not future.done():future.set_exception(ConnectionError('网页连接已断开'))
                receiver=asyncio.create_task(receive())
                try:
                    await activate(c,send)
                    async def workers():
                        commander=asyncio.create_task(command_loop(c,send))
                        try:await receiver
                        finally:commander.cancel();await asyncio.gather(commander,return_exceptions=True)
                    await until_stopped(c,workers())
                finally:receiver.cancel();await asyncio.gather(receiver,return_exceptions=True)
        finally:sock.close()
    elif c.config['platform']=='ios':
        from pymobiledevice3.services.webinspector import WebinspectorService
        async with await lockdown(c.config['device'],c.store.root) as ld:
            async with WebinspectorService(ld) as svc:
                pages=await svc.get_open_application_pages(2);wanted=c.config['target']
                page=next((p for p in pages if str(p.page.id_)==str(wanted.get('id')) and p.application.id_==wanted.get('appId')),None)
                if not page:raise ValueError('目标页面已关闭或不再允许检查，请重新读取页面')
                if c.config.get('inspectorMode')=='full':
                    from inspector_bridge import capture_full_ios
                    c.config['systemVersion']=str(ld.product_version)
                    if int(c.config['systemVersion'].split('.')[0])<13:raise ValueError('原完整检查器协议资源从 iOS 13 起提供；此设备可选基础检查器')
                    return await capture_full_ios(c,svc,page)
                session=await asyncio.wait_for(svc.inspector_session(page.application,page.page),15)
                original=session.response_methods['Target.dispatchMessageFromTarget']
                def dispatched(message):
                    content=json.loads(message['params']['message'])
                    if 'id' in content:original(message)
                    else:received(c,content)
                session.response_methods['Target.dispatchMessageFromTarget']=dispatched
                for method in ['Network.requestWillBeSent','Network.responseReceived','Network.loadingFinished','Network.loadingFailed','Console.messageAdded','Runtime.consoleAPICalled','DOM.documentUpdated','Debugger.paused','Debugger.scriptParsed','Debugger.resumed']:
                    session.response_methods[method]=lambda msg:received(c,msg)
                async def send(method,params):
                    result=await session.send_command(method,**params)
                    if isinstance(result,dict) and result.get('params',{}).get('message'):return json.loads(result['params']['message'])
                    return result
                try:
                    await activate(c,send)
                    async def workers():
                        cmd=asyncio.create_task(command_loop(c,send))
                        try:await session._receive_task
                        finally:cmd.cancel();await asyncio.gather(cmd,return_exceptions=True)
                    await until_stopped(c,workers())
                finally:
                    session._receive_task.cancel();await asyncio.gather(session._receive_task,return_exceptions=True)
                    with contextlib.suppress(Exception):await svc.teardown_inspector_socket(session.protocol.id_,page.application.id_,page.page.id_)
    else:raise ValueError('网页检查平台无效')
