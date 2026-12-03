"""Lossless WebKit page protocol transport; one selected page per capture.

The bundled inspector owns protocol IDs/Target multiplexing. Do not flatten its
commands into the simplified inspector API or manufacture successful replies.
"""
import asyncio, base64, contextlib, hashlib, json, queue, re, uuid
from pathlib import Path
from capture import event

MAX_MESSAGE = 64 * 1024 * 1024

def validate_message(value, depth=0):
    if not isinstance(value, dict) or depth > 4:
        raise ValueError('检查器协议消息无效')
    if type(value.get('id')) is not int or not 0 <= value['id'] <= 2**53-1:
        raise ValueError('检查器命令编号无效')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9]*\.[A-Za-z][A-Za-z0-9]*', str(value.get('method', ''))):
        raise ValueError('检查器命令名称无效')
    params = value.get('params', {})
    if not isinstance(params, dict):
        raise ValueError('检查器命令参数须为对象')
    if len(json.dumps(value, ensure_ascii=False).encode()) > 8*1024*1024:
        raise ValueError('检查器命令超过 8 MiB')
    if value['method'] in ('Target.sendMessageToTarget', 'Worker.sendMessageToWorker'):
        validate_message(json.loads(params.get('message', '')), depth+1)
    return value

def feed(store, key, channel, after=0):
    item = store.get(key)
    if item['kind'] != 'inspector' or item['config'].get('inspectorMode') != 'full':
        raise ValueError('此任务未使用完整检查器')
    if not re.fullmatch('[a-f0-9]{32}', channel) or after < 0:
        raise ValueError('检查器游标无效')
    messages=[]; size=0; cursor=after
    with store.db(key) as db:
        for row in db.execute("SELECT id,data FROM records WHERE id>? AND type='inspector-wire' AND json_extract(data,'$.channel')=? AND json_extract(data,'$.direction')='received' ORDER BY id LIMIT 100", (after, channel)):
            if messages and size+len(row['data'])>4*1024*1024:break
            data=json.loads(row['data']); messages.append(data['message']);cursor=row['id'];size+=len(row['data'])
    return {'messages':messages,'cursor':cursor,'state':item['state'],'error':item.get('error','')}

def save_export(store, key, payload):
    item=store.get(key)
    if item['kind']!='inspector':raise ValueError('此任务不是检查器任务')
    value=payload.get('content')
    if not isinstance(value,str):raise ValueError('导出内容无效')
    raw=base64.b64decode(value,validate=True) if payload.get('base64Encoded') else value.encode('utf-8')
    if len(raw)>64*1024*1024:raise ValueError('单次检查器导出上限 64 MiB')
    # Requested URLs are metadata only, never filesystem paths or fetch targets.
    source=str(payload.get('url',''))[:2000]
    suffix=Path(source.split('?')[0]).suffix.lower()
    if suffix not in ('.json','.har','.txt','.js','.css','.html','.heapsnapshot'):suffix='.json'
    name='inspector-'+uuid.uuid4().hex+suffix;file=store.folder(key)/'exports'/name
    file.write_bytes(raw)
    result={'file':'exports/'+name,'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'source':source}
    store.audit(key,'inspector.export',result)
    if item['state'] not in ('running','starting','stopping'):store.manifest(key)
    return result

class RawBridge:
    def __init__(self,c,connect,disconnect,send):
        self.c=c;self.connect=connect;self.disconnect=disconnect;self.send=send;self.channel=None

    def receive(self,channel,message):
        if channel!=self.channel:return
        if not isinstance(message,dict):raise ValueError('设备检查器返回非对象消息')
        if len(json.dumps(message,ensure_ascii=False).encode())>MAX_MESSAGE:
            self.c.append({'type':'gap','summary':'检查器单条消息超过 64 MiB，已停止；未截断后继续处理'})
            self.c.stop.set();raise ValueError('检查器消息超过 64 MiB')
        self.c.append({'type':'inspector-wire','summary':message.get('method','protocol response'),'channel':channel,'direction':'received','message':message})
        # Preserve original wire data above; project events for existing review/export.
        content=message
        for _ in range(5):
            if content.get('method') not in ('Target.dispatchMessageFromTarget','Worker.dispatchMessageFromWorker'):break
            content=json.loads(content['params']['message'])
        if 'method' in content:
            self.c.append({'type':'inspector-event','summary':content['method'],'event':content,'channel':channel})

    async def execute(self,params):
        if params.get('action')=='attach':
            if self.channel:await self.disconnect(self.channel)
            self.channel=uuid.uuid4().hex
            try:await self.connect(self.channel)
            except BaseException:self.channel=None;raise
            self.c.store.audit(self.c.key,'inspector.attach',{'channel':self.channel})
            return {'channel':self.channel}
        if params.get('action')!='send' or not self.channel or params.get('channel')!=self.channel:
            raise ValueError('检查器连接已更换，请重新打开当前面板')
        message=validate_message(params.get('message'))
        self.c.append({'type':'inspector-wire','summary':message['method'],'direction':'sent','channel':self.channel,'message':message})
        await self.send(self.channel,message)
        return {'sent':True}

    async def run(self):
        try:
            while not self.c.stop.is_set():
                try:cmd=self.c.commands.get_nowait()
                except queue.Empty:await asyncio.sleep(.01);continue
                try:
                    if cmd.get('command')!='inspector-wire':raise ValueError('完整检查器请使用原始协议通道')
                    result=await asyncio.wait_for(self.execute(cmd.get('params',{})),10)
                    event('command-result',requestId=cmd['requestId'],result=result)
                except Exception as ex:event('command-result',requestId=cmd['requestId'],error=str(ex))
        finally:
            if self.channel:
                with contextlib.suppress(Exception):await self.disconnect(self.channel)

async def capture_full_ios(c,svc,page):
    from devices import until_stopped
    original=svc.receive_handlers['_rpc_applicationSentData:']
    async def connect(channel):await svc.setup_inspector_socket(channel,page.application.id_,page.page.id_)
    async def disconnect(channel):await svc.teardown_inspector_socket(channel,page.application.id_,page.page.id_)
    async def send(channel,message):await svc.send_socket_data(channel,page.application.id_,page.page.id_,message)
    bridge=RawBridge(c,connect,disconnect,send)
    async def receive(arg):
        if arg.get('WIRDestinationKey')==bridge.channel:
            try:bridge.receive(bridge.channel,json.loads(arg['WIRMessageDataKey']))
            except Exception as ex:
                event('error',error=str(ex));c.stop.set()
        else:await original(arg)
    svc.receive_handlers['_rpc_applicationSentData:']=receive
    disconnected=asyncio.Event();svc.on_connection_lost=disconnected.set
    event('ready',connection={'device':c.config['device'],'platform':'ios','page':page.page.web_title,'format':'WebKit full protocol','inspectorMode':'full','systemVersion':c.config['systemVersion']})
    async def workers():
        runner=asyncio.create_task(bridge.run());lost=asyncio.create_task(disconnected.wait())
        try:
            done,_=await asyncio.wait([runner,lost],return_when=asyncio.FIRST_COMPLETED)
            if lost in done:raise ConnectionError('iPhone 检查器连接已断开；已接收协议和导出文件保留')
            await runner
        finally:
            runner.cancel();lost.cancel();await asyncio.gather(runner,lost,return_exceptions=True)
    try:await until_stopped(c,workers())
    finally:svc.receive_handlers['_rpc_applicationSentData:']=original
