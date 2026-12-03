import importlib.metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid
from storage import Store,atomic_json,utc

KINDS={
 'proxy':{'name':'HTTPS代理抓包','description':'设置代理与 CA，查看 HTTP、HTTPS 请求响应及 WebSocket。','requires':[]},
 'pcap':{'name':'IOS数据流抓包','description':'USB 连接 iPhone，按 App / 进程采集网络包并保存 PCAPNG。','requires':['ios']},
 'tls':{'name':'数据流暴力抓包','description':'选择 Frida 设备与进程，采集 TLS 接口的明文读写数据。','requires':['frida']},
 'diagnostics':{'name':'HTTPS暴力抓包','description':'检查 CFNetwork 描述文件，通过 HTTP 诊断通道采集并保存 HAR。','requires':['ios']},
 'inspector':{'name':'Webkit抓包','description':'选择 iOS / Android 设备与网页，打开 Network、Console、DOM 和源码调试。','requires':['inspector']},
}

def command():
    return [sys.executable] if getattr(sys,'frozen',False) else [sys.executable,'-X','utf8',str(Path(__file__).with_name('main.py'))]

def child_env(root):
    env=dict(os.environ,PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
    # Keep phone pairing records and SDK caches in this module, not another module's profile.
    home=Path(root)/'runtime-profile';home.mkdir(exist_ok=True)
    env['HOME']=str(home);env['USERPROFILE']=str(home)
    for name,sub in [('APPDATA','Roaming'),('LOCALAPPDATA','Local')]:
        path=home/sub;path.mkdir(exist_ok=True);env[name]=str(path)
    return env

class Engine:
    def __init__(self,root):
        self.store=Store(root);self.root=self.store.root
        self.running={};self.lock=threading.RLock();self.pending={};self.operations=set()
        from adb_connection import AdbConnection
        self.adb=AdbConnection()
        from device_watch import DeviceWatch
        self.device_watch=DeviceWatch(self.adb.ensure)
        for item in self.store.list():
            if item['state'] in ('starting','running','stopping'):
                self.store.save(item['id'],state='interrupted',error='上次进程未正常结束；已保存文件保留，请核对缺口。')
                self.store.audit(item['id'],'session.interrupted',{})
            folder=self.store.folder(item['id']);active=(folder/'active-authority').resolve()
            if active.is_relative_to(folder) and active.is_dir():
                for file in active.iterdir():
                    if file.is_file() and file.resolve().is_relative_to(folder):file.unlink(missing_ok=True)
    def status(self):
        deps={'proxyRules':'Go / Goja'}
        for name in ['mitmproxy','frida','pymobiledevice3']:
            try:deps[name]=importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:deps[name]=None
        import system_proxy
        return {'module':'network.forensics','version':'0.3.6-alpha.1','dataRoot':str(self.root),'providers':KINDS,'dependencies':deps,'active':list(self.running),'systemProxy':system_proxy.status(self.root)}
    def operation(self,name,payload=None,timeout=18):
        env=child_env(self.root)
        if name=='devices' or (name in ('targets','mobile-certificate') and (payload or {}).get('platform')=='android'):
            try:env['PACKAGETRACE_NETWORK_ADB_PORT']=str(self.adb.ensure((payload or {}).get('device') if name!='devices' else None))
            except (OSError,ValueError):
                if name!='devices':raise
        proc=subprocess.Popen(command()+['--operation',name],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace',env=env,creationflags=0x08000000 if os.name=='nt' else 0)
        with self.lock:self.operations.add(proc)
        try:
            stdout,_=proc.communicate(json.dumps({'root':str(self.root),'payload':payload or {}}),timeout=timeout)
        except subprocess.TimeoutExpired:
            self.kill_owned(proc);proc.communicate();raise
        finally:
            with self.lock:self.operations.discard(proc)
        try:result=json.loads(stdout)
        except ValueError:raise RuntimeError('设备接口未返回有效结果，请检查组件与设备连接。')
        if not result.get('ok'):raise ValueError(result.get('error','设备操作失败'))
        return result['result']
    def validate(self,payload):
        config=dict(payload);kind=config.get('kind','proxy')
        if kind not in KINDS:raise ValueError('未知采集类型')
        config['kind']=kind
        config['maxMiB']=max(32,min(16384,int(config.get('maxMiB',2048))))
        config['bodyLimitKiB']=max(16,min(16384,int(config.get('bodyLimitKiB',2048))))
        if kind=='proxy':
            host=config.get('listenHost','127.0.0.1')
            if host not in ('127.0.0.1','0.0.0.0'):raise ValueError('监听地址无效')
            port=int(config.get('port',9080))
            if not 1024<=port<=65535:raise ValueError('代理端口须在 1024–65535 之间')
            config.update(listenHost=host,port=port)
            if len(config.get('script',''))>65536:raise ValueError('拦截脚本不得超过 64 KiB')
            from proxy_core import ProxyCore
            checker=ProxyCore(config)
            try:config.update(checker.config)
            finally:checker.close()
        elif kind=='tls':
            if int(config.get('pid',0))<=0:raise ValueError('请选择目标进程')
            config['pid']=int(config['pid'])
            if not config.get('device'):raise ValueError('请选择 Frida 设备')
        elif kind in ('pcap','diagnostics'):
            if not re.fullmatch(r'[A-Za-z0-9-]{6,80}',str(config.get('device',''))):raise ValueError('请选择已配对的 iPhone')
            if kind=='pcap':
                from devices import validate_process_filter
                config['processFilter']=validate_process_filter(config.get('processFilter'))
            if kind=='diagnostics':
                from diagnostics import selected_pids
                config['diagnosticPids']=selected_pids(config)
                config['enableHar']=True
        elif kind=='inspector':
            if not config.get('device') or not config.get('target'):raise ValueError('请选择设备与网页目标')
            if config.get('platform') not in ('ios','android') or not isinstance(config['target'],dict):raise ValueError('网页目标无效')
            config['inspectorMode']=config.get('inspectorMode','full' if config['platform']=='ios' else 'simple')
            if config['inspectorMode'] not in ('simple','full') or (config['inspectorMode']=='full' and config['platform']!='ios'):raise ValueError('完整 WebKit 检查器适用于 iOS 页面')
        return config
    def start(self,payload):
        config=self.validate(payload);kind=config['kind']
        env=child_env(self.root)
        if kind=='inspector' and config.get('platform')=='android':env['PACKAGETRACE_NETWORK_ADB_PORT']=str(self.adb.ensure(config.get('device')))
        with self.lock:
            if kind=='proxy':
                import authority
                authority.ensure(self.root)
            if len(self.running)>=4:raise ValueError('最多同时运行 4 个采集任务，请先结束一个任务。')
            if kind=='diagnostics' and any(self.store.get(k)['kind']=='diagnostics' and self.store.get(k)['config'].get('device')==config['device'] for k in self.running):raise ValueError('所选 iPhone 已有 HTTP 诊断采集，请先结束以避免通道冲突。')
            if kind=='proxy' and any(self.store.get(k)['kind']=='proxy' and p.poll() is None for k,p in self.running.items()):raise ValueError('已有代理任务运行，请先结束以避免监听和证书冲突。')
            if kind=='inspector' and any(self.store.get(k)['kind']=='inspector' and self.store.get(k)['config'].get('device')==config['device'] and self.store.get(k)['config'].get('target')==config['target'] for k in self.running):raise ValueError('此网页已有检查任务，请在该任务中操作')
            item=self.store.create(kind,config);key=item['id']
            try:proc=subprocess.Popen(command()+['--capture'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace',bufsize=1,env=env,creationflags=0x08000000 if os.name=='nt' else 0)
            except Exception as ex:self.store.save(key,state='failed',error=str(ex));raise
            self.running[key]=proc
            proc.stdin.write(json.dumps({'root':str(self.root),'key':key})+'\n');proc.stdin.flush()
            threading.Thread(target=self.watch,args=(key,proc),daemon=True).start()
            threading.Thread(target=self.drain,args=(key,proc),daemon=True).start()
            threading.Thread(target=self.deadline,args=(key,proc),daemon=True).start()
        return item
    def kill_owned(self,proc):
        import psutil
        try:
            parent=psutil.Process(proc.pid);children=parent.children(recursive=True)
            for child in reversed(children):
                try:child.kill()
                except psutil.NoSuchProcess:pass
            parent.kill()
        except psutil.NoSuchProcess:pass
    def deadline(self,key,proc):
        start=time.monotonic();stopping=None
        while proc.poll() is None:
            state=self.store.get(key)['state']
            if state=='starting' and time.monotonic()-start>(90 if self.store.get(key)['kind']=='diagnostics' else 35):
                self.store.audit(key,'capture.start_timeout',{});self.kill_owned(proc);return
            if state=='stopping':
                stopping=stopping or time.monotonic()
                if time.monotonic()-stopping>12:
                    self.store.audit(key,'capture.stop_timeout',{});self.kill_owned(proc);return
            time.sleep(.25)
    def drain(self,key,proc):
        count=0
        with (self.store.folder(key)/'engine.log').open('w',encoding='utf-8') as log:
            for line in proc.stderr:
                if count<65536:log.write(line[:4096]);log.flush();count+=len(line)
    def watch(self,key,proc):
        error='';seen_ready=False
        try:
            for line in proc.stdout:
                try:event=json.loads(line)
                except ValueError:continue
                if event.get('type')=='ready':
                    seen_ready=True
                    if self.store.get(key)['state']=='starting':self.store.save(key,state='running',connection=event.get('connection',{}))
                elif event.get('type')=='error':error=str(event.get('error','采集失败'))[:2000]
                elif event.get('type')=='progress':self.store.save(key,count=event.get('count',0),bytes=event.get('bytes',0))
                elif event.get('type')=='command-result':
                    with self.lock:
                        pending=self.pending.get((key,event.get('requestId')))
                        if pending:pending[1].update(event);pending[0].set()
            code=proc.wait()
            current=self.store.get(key)
            if error or code!=0:self.store.save(key,state='failed',error=error or f'采集进程异常退出（{code}），请核对已保存数据。')
            elif current['state']=='stopping' or seen_ready:self.store.save(key,state='stopped',error='')
            else:self.store.save(key,state='failed',error='采集尚未就绪即结束')
            self.store.manifest(key)
        except Exception as ex:
            self.store.save(key,state='failed',error=str(ex)[:2000])
        finally:
            try:
                import system_proxy
                if system_proxy.status(self.root).get('active') and system_proxy.status(self.root).get('session')==key:system_proxy.restore(self.root)
            except Exception as ex:self.store.audit(key,'system_proxy.restore_conflict',{'error':str(ex)})
            with self.lock:
                self.running.pop(key,None)
                for (task,_),pending in self.pending.items():
                    if task==key:pending[1].update(error='采集通道已结束');pending[0].set()
            for stream in [proc.stdin,proc.stdout,proc.stderr]:
                try:stream.close()
                except Exception:pass
    def stop(self,key):
        with self.lock:
            proc=self.running.get(key)
            if not proc:return self.store.get(key)
            self.store.save(key,state='stopping');self.store.audit(key,'session.stop_requested',{})
            try:proc.stdin.write('{"command":"stop"}\n');proc.stdin.flush()
            except (OSError,ValueError):pass
        return self.store.get(key)
    def inspector_command(self,key,payload):
        return self.capture_command(key,payload,'inspector')
    def capture_command(self,key,payload,command_name):
        expected={'inspector':'inspector','inspector-wire':'inspector','pcap-filter':'pcap','proxy-config':'proxy'}
        if command_name not in expected or self.store.get(key)['kind']!=expected[command_name]:raise ValueError('此任务不支持这项操作')
        limit=8*1024*1024 if command_name=='inspector-wire' else 131072
        if len(json.dumps(payload,ensure_ascii=False).encode('utf-8'))>limit:raise ValueError('命令参数超过通道上限')
        if command_name=='inspector-wire' and self.store.get(key)['config'].get('inspectorMode')!='full':raise ValueError('此任务未使用完整检查器')
        request_id=uuid.uuid4().hex;signal=threading.Event();result={}
        with self.lock:
            proc=self.running.get(key)
            if not proc or self.store.get(key)['state']!='running':raise ValueError('采集会话未连接')
            self.pending[(key,request_id)]=(signal,result)
            try:proc.stdin.write(json.dumps({'command':command_name,'requestId':request_id,'method':payload.get('method'),'params':payload.get('params',{})})+'\n');proc.stdin.flush()
            except BaseException:self.pending.pop((key,request_id),None);raise
        try:
            if not signal.wait(13):raise RuntimeError('采集命令等待超时')
            if result.get('error'):raise ValueError(result['error'])
            return result.get('result')
        finally:
            with self.lock:self.pending.pop((key,request_id),None)
    def shutdown(self):
        self.device_watch.close()
        with self.lock:
            for proc in list(self.operations):self.kill_owned(proc)
        for key in list(self.running):self.stop(key)
        end=time.monotonic()+12
        while self.running and time.monotonic()<end:time.sleep(.1)
        for key,proc in list(self.running.items()):
            try:self.kill_owned(proc);self.store.audit(key,'session.forced_stop',{'reason':'退出等待超时'})
            except OSError:pass
        self.adb.close()
