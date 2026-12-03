"""Independent collector process. Stdout is status only; evidence goes to its session."""
import asyncio
import base64
import datetime as dt
import fnmatch
import json
from pathlib import Path
import sys
import threading
import time
import queue
from storage import Store,utc

_output_lock=threading.Lock()
def event(kind,**data):
    with _output_lock:print(json.dumps({'type':kind,**data},ensure_ascii=False),flush=True)

class Capture:
    def __init__(self,root,key):
        self.store=Store(root);self.key=key;self.folder=self.store.folder(key)
        self.item=self.store.get(key);self.config=self.item['config']
        self.stop=threading.Event();self.count=0;self.bytes=0;self.commands=queue.Queue(maxsize=32);self.lock=threading.RLock()
    def append(self,data,body=None):
        with self.lock:
            self.bytes+=len(body or b'')+len(json.dumps(data,ensure_ascii=False).encode())
            self.store.append(self.key,data,body);self.count+=1
            if self.count%10==0:event('progress',count=self.count,bytes=self.bytes)
            if self.bytes>self.config['maxMiB']*1024*1024:
                self.store.audit(self.key,'capture.budget_reached',{'bytes':self.bytes});self.stop.set()
    async def wait(self):
        while not self.stop.is_set():await asyncio.sleep(.1)

async def proxy(c):
    try:await _proxy(c)
    finally:
        if getattr(c,'rule_core',None):c.rule_core.close()
        # All generated authority copies are session-local. Never retain a plaintext CA key.
        folder=c.folder/'active-authority'
        if folder.exists():
            for file in folder.iterdir():
                if file.is_file():file.unlink(missing_ok=True)

async def _proxy(c):
    from mitmproxy import options,io
    from mitmproxy.tools.dump import DumpMaster
    import authority
    from proxy_core import ProxyCore
    core=c.rule_core=ProxyCore(c.config)
    temp=c.folder/'active-authority';secret=authority.activate(c.store.root,temp)
    opts=options.Options(listen_host=c.config['listenHost'],listen_port=c.config['port'],confdir=str(temp),ssl_insecure=False)
    master=DumpMaster(opts,with_termlog=False,with_dumper=False)
    master.options.update(body_size_limit=f"{c.config['bodyLimitKiB']}k",connection_strategy='lazy')
    if c.config.get('upstreamCA'):
        key=c.config['upstreamCA']
        import re
        if not re.fullmatch(r'[a-f0-9]{32}',key):raise ValueError('上游 CA 文件编号无效')
        trusted=c.store.root/'uploads'/key
        if not trusted.is_file():raise ValueError('上游 CA 文件不存在')
        master.options.update(ssl_verify_upstream_trusted_ca=str(trusted))
    raw=(c.folder/'originals'/'flows.mitm').open('wb');writer=io.FlowWriter(raw)
    originals={}
    def allowed(flow):
        # Request eligibility is pinned before forwarding. Updating a rule must
        # never lose the response of an already accepted request.
        if 'packagetrace_capture' not in flow.metadata:
            result=core.match(flow.request.pretty_url,flow.request.method)
            flow.metadata.update(packagetrace_capture=result['allowed'],packagetrace_rule_revision=result['revision'])
        return flow.metadata['packagetrace_capture']
    def headers(message):return [{'name':k,'value':v} for k,v in message.headers.items(multi=True)]
    def encoded(message):
        if message is None:return {'size':0,'mimeType':'','text':''}
        data=message.get_content(strict=False) or b''
        return {'size':len(data),'compression':len(data)-len(message.raw_content or b''),'mimeType':message.headers.get('content-type',''),'text':base64.b64encode(data).decode(),'encoding':'base64'}
    async def modify(flow,name):
        try:
            result=core.transform(name,flow)
            for line in result['logs']:c.append({'type':'script-log','summary':line,'flowId':flow.id,'revision':result['revision']})
            if result['applied']:
                c.append({'type':'transformation','time':utc(),'summary':name+' '+flow.request.pretty_url,'flowId':flow.id,'before':result['before'],'after':result['value'],'revision':result['revision'],'engine':'go/goja'})
                flow.metadata['packagetrace_modified']=True
        except Exception as ex:
            c.append({'type':'script-error','summary':'拦截脚本失败，当前流量已中断并停止任务','error':str(ex)[:500]});flow.kill();c.stop.set();event('error',error=str(ex));raise
    class Addon:
        def running(self):event('ready',connection={'host':c.config['listenHost'],'port':c.config['port'],'certificate':'certificate.pem','certificateAutoInstalled':False})
        async def request(self,flow):
            try:
                if allowed(flow):
                    originals[flow.id]=flow.request.copy()
                    await modify(flow,'handleRequest')
            except Exception as ex:
                flow.kill();c.stop.set();event('error',error=str(ex))
        async def response(self,flow):
            if not allowed(flow):return
            before=flow.copy();before.request=originals.pop(flow.id,before.request);writer.add(before);raw.flush()
            await modify(flow,'handleResponse')
            req=flow.request;res=flow.response
            start=req.timestamp_start;elapsed=max(0,(res.timestamp_end or time.time())-start)*1000
            entry={'startedDateTime':dt.datetime.fromtimestamp(start,dt.timezone.utc).isoformat(),'time':elapsed,
                'request':{'method':req.method,'url':req.pretty_url,'httpVersion':req.http_version,'headers':headers(req),'queryString':[{'name':k,'value':v} for k,v in req.query.items(multi=True)],'cookies':[],'headersSize':-1,'bodySize':len(req.raw_content or b''),'postData':{'mimeType':req.headers.get('content-type',''),'text':req.get_text(strict=False) or ''},'_bodyBase64':base64.b64encode(req.get_content(strict=False) or b'').decode()},
                'response':{'status':res.status_code,'statusText':res.reason,'httpVersion':res.http_version,'headers':headers(res),'cookies':[],'content':encoded(res),'redirectURL':res.headers.get('location',''),'headersSize':-1,'bodySize':len(res.raw_content or b'')},
                'cache':{},'timings':{'send':0,'wait':elapsed,'receive':0},'_flowId':flow.id,'_modified':bool(flow.metadata.get('packagetrace_modified'))}
            c.append({'type':'http','time':utc(),'summary':f'{req.method} {res.status_code} {req.pretty_url}','har':entry,'flowId':flow.id})
        def error(self,flow):
            if not allowed(flow):return
            before=flow.copy();before.request=originals.pop(flow.id,before.request)
            writer.add(before);raw.flush();c.append({'type':'error','summary':flow.request.pretty_url,'error':str(flow.error),'flowId':flow.id})
        def websocket_message(self,flow):
            if not allowed(flow):return
            message=flow.websocket.messages[-1];c.append({'type':'websocket','summary':flow.request.pretty_url,'fromClient':message.from_client,'flowId':flow.id,'messageType':int(message.type)},message.content)
    async def updates():
        while not c.stop.is_set():
            try:cmd=c.commands.get_nowait()
            except queue.Empty:await asyncio.sleep(.05);continue
            try:
                proposal={**c.config,**cmd.get('params',{})}
                result=core.configure(proposal)
                try:
                    c.config.update(result['config']);c.store.save(c.key,config=c.config)
                    c.store.audit(c.key,'proxy.rules_updated',{'revision':result['revision'],'config':result['config'],'effectiveAfterRecord':c.count})
                except Exception:
                    # Do not keep capturing with a change that could not be recorded.
                    c.stop.set();event('error',error='规则已切换但无法保存变更记录，采集已停止');raise
                event('command-result',requestId=cmd['requestId'],result=result)
            except Exception as ex:
                if core.proc.poll() is not None:c.stop.set();event('error',error='Go 规则进程已退出，采集已停止')
                event('command-result',requestId=cmd['requestId'],error=str(ex))
    master.addons.add(Addon());updater=asyncio.create_task(updates())
    work=asyncio.create_task(master.run());cancel=asyncio.create_task(c.wait())
    try:
        done,_=await asyncio.wait([work,cancel],return_when=asyncio.FIRST_COMPLETED)
        if work in done:await work
    finally:
        master.shutdown();cancel.cancel();updater.cancel();await asyncio.gather(updater,return_exceptions=True)
        try:await asyncio.wait_for(work,8)
        finally:
            raw.close()
            # Only remove the exact ephemeral private file created by this collector.
            secret.unlink(missing_ok=True)

async def tls(c):
    import frida
    device=frida.get_device(c.config['device'],timeout=8)
    session=device.attach(c.config['pid']);path=Path(__file__).with_name('tls_agent.js')
    script=session.create_script(path.read_text('utf-8'))
    def message(msg,data):
        if msg['type']=='send':
            payload=msg['payload'];payload['summary']=f"{payload.get('direction','')} {payload.get('library','')} {payload.get('function',payload.get('type',''))}".strip()
            payload['device']=c.config['device'];payload['hostReceivedAt']=utc();c.append(payload,data)
        elif msg['type']=='error':
            c.append({'type':'adapter-error','summary':'注入脚本错误','error':msg.get('description','')});c.stop.set()
    script.on('message',message)
    def detached(reason,*_):
        c.append({'type':'gap','summary':'目标进程或注入连接已断开','reason':reason});c.stop.set()
    session.on('detached',detached)
    try:
        script.load();event('ready',connection={'device':c.config['device'],'pid':c.config['pid'],'mode':'TLS API hooks','peerAddressMode':'public socket getter; availability recorded per event'})
        await c.wait()
    finally:
        session.off('detached',detached)
        try:script.unload()
        except frida.InvalidOperationError:pass
        try:session.detach()
        except frida.InvalidOperationError:pass

def main(config):
    c=Capture(config['root'],config['key'])
    def commands():
        for line in sys.stdin:
            try:
                command=json.loads(line)
                if command.get('command')=='stop':break
                if command.get('command') in ('inspector','inspector-wire','proxy-config'):
                    try:c.commands.put_nowait(command)
                    except queue.Full:event('command-result',requestId=command.get('requestId'),error='命令队列已满')
                elif command.get('command')=='pcap-filter':
                    try:
                        if c.item['kind']!='pcap':raise ValueError('当前通道不是 IOS 数据流抓包')
                        from devices import validate_process_filter
                        value=validate_process_filter(command.get('params',{}).get('process',''))
                        with c.lock:
                            before=c.config.get('processFilter','');c.config['processFilter']=value
                            c.store.audit(c.key,'pcap.process_changed',{'before':before,'after':value,'effectiveAfterRecord':c.count})
                            c.store.save(c.key,config=c.config)
                        event('command-result',requestId=command.get('requestId'),result={'processFilter':value})
                    except Exception as ex:event('command-result',requestId=command.get('requestId'),error=str(ex))
            except ValueError:continue
        c.stop.set()
    threading.Thread(target=commands,daemon=True).start()
    async def run():
        if c.item['kind']=='proxy':await proxy(c)
        elif c.item['kind']=='tls':await tls(c)
        else:
            from devices import capture_device,until_stopped
            # Cancelling during pairing/tunnel startup must unwind the provider scope,
            # not wait for "ready" before noticing the user's stop request.
            await until_stopped(c,capture_device(c))
    try:asyncio.run(run())
    except Exception as ex:
        c.store.audit(c.key,'capture.error',{'type':type(ex).__name__,'message':str(ex)[:2000]})
        event('error',error=f'{type(ex).__name__}: {ex}');return 1
    finally:event('progress',count=c.count,bytes=c.bytes)
    return 0
