"""Private Go rule/script component; Python only adapts collector messages."""
import base64,json,os,queue,subprocess,sys,threading
from pathlib import Path

DEFAULT_SCRIPT='''// SniffMaster 兼容格式；Header 的每一项是字符串数组。
function handleRequest(request) { return request; }
function handleResponse(response) { return response; }
function filterUrl() { return []; } // 空数组应用于全部 URL
'''

def normalize(config):
    capture=config.get('captureFilter')
    if capture is None:
        capture={'rule':[config['urlFilter']] if config.get('urlFilter') else [],'method':[config['methodFilter']] if config.get('methodFilter') else [],'ruleType':0}
    return {'captureFilter':capture,'script':config.get('script',''),'scriptFormat':config.get('scriptFormat','packagetrace'),'scriptEnabled':config.get('scriptEnabled',bool(config.get('script','').strip())),'scriptUrlFilter':config.get('scriptUrlFilter','')}

def executable():
    root=Path(sys.executable).parent.parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent.parent
    path=root/'tools'/'NetworkCore.exe'
    if not path.is_file():raise RuntimeError('缺少 Go 网络核心，请重新构建或补全本模块 tools 目录')
    return path

class ProxyCore:
    def __init__(self,config):
        self.lock=threading.Lock();self.closed=threading.Event();self.responses=queue.Queue()
        self.proc=subprocess.Popen([str(executable())],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=0x08000000 if os.name=='nt' else 0)
        threading.Thread(target=self._read,daemon=True).start();threading.Thread(target=self._budget,daemon=True).start()
        try:self.configure(config)
        except BaseException:self.close();raise
    def _read(self):
        try:
            while not self.closed.is_set():
                line=self.proc.stdout.readline(96*1024*1024)
                if not line:break
                self.responses.put(json.loads(line))
        except Exception:pass
        finally:self.responses.put({'ok':False,'error':'Go 规则引擎已退出；任务不能继续使用旧结果'})
    def _budget(self):
        import psutil
        try:
            proc=psutil.Process(self.proc.pid)
            while not self.closed.wait(.05):
                if proc.memory_info().rss>256*1024*1024:self.proc.kill();return
        except (psutil.Error,OSError):pass
    def call(self,op,**payload):
        with self.lock:
            try:
                raw=json.dumps({'op':op,**payload},ensure_ascii=False).encode('utf-8')+b'\n'
                if len(raw)>90*1024*1024:raise ValueError('规则消息超过 90 MiB')
                self.proc.stdin.write(raw);self.proc.stdin.flush();response=self.responses.get(timeout=4)
            except (OSError,queue.Empty,ValueError) as ex:
                self.proc.kill();raise RuntimeError('Go 规则引擎响应失败或超过资源限制') from ex
            if not response.get('ok'):raise ValueError(response.get('error','Go 规则执行失败'))
            return response['result']
    def configure(self,config):
        normalized=normalize(config);result=self.call('configure',config=normalized);self.config=normalized;return result
    def match(self,url,method):return self.call('match',url=url,method=method)
    def transform(self,phase,flow):
        msg=flow.request if phase=='handleRequest' else flow.response
        raw=msg.get_content(strict=False) or b''
        try:text=raw.decode('utf-8');binary=any(ord(ch)<32 and ch not in '\r\n\t' for ch in text)
        except UnicodeDecodeError:text='';binary=True
        headers={}
        for key,value in msg.headers.items(multi=True):headers.setdefault(key,[]).append(value)
        if self.config['scriptFormat']=='sniffmaster':
            value={'URL':flow.request.pretty_url,'Method':flow.request.method,'Header':headers,'Body':base64.b64encode(raw).decode() if binary else text,'IsBase64Body':binary}
            if phase=='handleResponse':value['StatusCode']=msg.status_code
        else:value={'url':flow.request.pretty_url,'method':flow.request.method,'status':getattr(msg,'status_code',None),'headers':dict(msg.headers),'body':msg.get_text(strict=False) or ''}
        result=self.call('transform',phase=phase,url=flow.request.pretty_url,method=flow.request.method,value=value)
        result['before']=value
        if not result['applied']:return result
        after=result['value'];legacy=self.config['scriptFormat']=='sniffmaster'
        header_key,body_key,status_key=('Header','Body','StatusCode') if legacy else ('headers','body','status')
        # Validate the entire edit before mutating the live request/response.
        from mitmproxy.http import Headers
        new_headers=None;new_body=None;new_status=None;new_url=None;new_method=None
        url_key,method_key=('URL','Method') if legacy else ('url','method')
        for key in (url_key,method_key):
            if key in after and after[key]!=value[key] and phase!='handleRequest':raise ValueError('URL/方法只能在 handleRequest 中修改')
        if url_key in after and after[url_key]!=value[url_key]:
            from urllib.parse import urlsplit
            new_url=after[url_key]
            if not isinstance(new_url,str) or any(ord(c)<=32 or ord(c)==127 for c in new_url):raise ValueError('脚本 URL 无效')
            parsed=urlsplit(new_url)
            if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:raise ValueError('脚本 URL 须为无账号和片段的 HTTP/HTTPS 地址')
            # Let the actual proxy parser validate ports/encoding before mutation.
            checked=flow.request.copy();checked.url=new_url
        if method_key in after and after[method_key]!=value[method_key]:
            import re
            new_method=after[method_key]
            if not isinstance(new_method,str) or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,32}",new_method):raise ValueError('脚本 HTTP 方法无效')
        if header_key in after and after[header_key]!=value[header_key]:
            pairs=[]
            if not isinstance(after[header_key],dict):raise ValueError('脚本 Header 必须是对象')
            for key,values in after[header_key].items():
                if not isinstance(key,str) or any(c in key for c in '\r\n:') or not key:raise ValueError('脚本请求头名称无效')
                values=values if legacy else [values]
                if not isinstance(values,list) or any(not isinstance(v,str) or '\r' in v or '\n' in v for v in values):raise ValueError('脚本 Header 值必须是字符串数组')
                pairs.extend((key.encode('ascii'),v.encode('latin1')) for v in values)
            new_headers=Headers(pairs)
        if body_key in after and (after[body_key]!=value[body_key] or (legacy and after.get('IsBase64Body')!=value['IsBase64Body'])):
            if not isinstance(after[body_key],str):raise ValueError('脚本 Body 必须是字符串')
            new_body=base64.b64decode(after[body_key],validate=True) if legacy and after.get('IsBase64Body') else after[body_key].encode('utf-8')
            if len(new_body)>16*1024*1024:raise ValueError('脚本正文超过 16 MiB')
        if phase=='handleResponse' and status_key in after:
            new_status=after[status_key]
            if isinstance(new_status,bool) or not isinstance(new_status,int) or not 100<=new_status<=599:raise ValueError('脚本响应状态码无效')
        if new_headers is not None:msg.headers=new_headers
        if new_url is not None:flow.request.url=new_url
        if new_method is not None:flow.request.method=new_method
        if new_body is not None:msg.content=new_body
        if new_status is not None:msg.status_code=new_status
        return result
    def close(self):
        self.closed.set()
        try:self.proc.stdin.close();self.proc.wait(timeout=1)
        except (OSError,subprocess.TimeoutExpired):self.proc.kill();self.proc.wait()
        if self.proc.stdout:self.proc.stdout.close()
