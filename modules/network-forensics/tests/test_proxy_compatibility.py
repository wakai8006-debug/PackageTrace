import pathlib,sys,threading,time,unittest
ENGINE=pathlib.Path(__file__).resolve().parents[1]/'engine';sys.path.insert(0,str(ENGINE))
from proxy_core import ProxyCore
import test_network as network_fixture
from test_network import wait

class RuleContract(unittest.TestCase):
    def test_invalid_update_retains_previous_configuration(self):
        core=ProxyCore({'captureFilter':{'rule':['*/keep'],'method':['HEAD','GET'],'ruleType':0}})
        try:
            self.assertTrue(core.match('http://fixture.invalid/keep','HEAD')['allowed'])
            with self.assertRaises(ValueError):core.configure({'captureFilter':{'rule':['['],'ruleType':1}})
            self.assertFalse(core.match('http://fixture.invalid/drop','GET')['allowed'])
            self.assertEqual(core.match('http://fixture.invalid/keep','GET')['revision'],1)
        finally:core.close()

class ProxyCompatibility(unittest.TestCase):
    setUp=network_fixture.Integration.setUp;tearDown=network_fixture.Integration.tearDown;start=network_fixture.Integration.start
    def test_rewrite_destination_and_method_preserves_original(self):
        import requests,http.server
        seen=[]
        class Destination(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                raw=self.rfile.read(int(self.headers.get('Content-Length',0)));seen.append((self.path,self.headers['Host'],raw));self.send_response(200);self.end_headers();self.wfile.write(raw)
        target=http.server.ThreadingHTTPServer(('127.0.0.1',0),Destination);threading.Thread(target=target.serve_forever,daemon=True).start()
        try:
            destination=f'http://127.0.0.1:{target.server_port}/rewritten'
            key,p=self.start(script='function handleRequest(r){r.URL="'+destination+'";r.Method="POST";r.Body="rewritten payload";return r}',scriptFormat='sniffmaster',scriptEnabled=True)
            original=f'http://127.0.0.1:{self.http.server_port}/original'
            response=requests.get(original,proxies={'http':f'http://127.0.0.1:{p}'},timeout=8)
            self.assertEqual(response.content,b'rewritten payload');self.assertEqual(seen,[('/rewritten',f'127.0.0.1:{target.server_port}',b'rewritten payload')])
            self.engine.stop(key);wait(self.engine,key,'stopped')
            from mitmproxy.io import FlowReader
            with (self.engine.store.folder(key)/'originals/flows.mitm').open('rb') as f:flows=list(FlowReader(f).stream())
            self.assertEqual(flows[0].request.url,original);self.assertEqual(flows[0].request.method,'GET')
            saved=self.engine.store.records(key,type='http')['items'][0]['data']['har']['request'];self.assertEqual(saved['url'],destination);self.assertEqual(saved['method'],'POST')
        finally:target.shutdown();target.server_close()
    def test_original_fields_binary_headers_and_filter_url(self):
        import requests
        script='''function filterUrl(){return ["*/keep"]} function handleRequest(r){if(r.IsBase64Body)r.Body=btoa(atob(r.Body)+String.fromCharCode(254));return r} function handleResponse(r){r.StatusCode=201;r.Header['set-cookie']=['a=1','b=2'];console.log('legacy-response');return r}'''
        key,p=self.start(script=script,scriptFormat='sniffmaster',scriptEnabled=True)
        base=f'http://127.0.0.1:{self.http.server_port}';proxy={'http':f'http://127.0.0.1:{p}'};binary=b'\x00\xff\x81'
        keep=requests.post(base+'/keep',data=binary,proxies=proxy,timeout=8)
        self.assertEqual(keep.status_code,201);self.assertEqual(keep.content,binary+b'\xfe');self.assertEqual(keep.raw.headers.getlist('set-cookie'),['a=1','b=2'])
        drop=requests.post(base+'/other',data=binary,proxies=proxy,timeout=8);self.assertEqual(drop.status_code,200);self.assertEqual(drop.content,binary)
        self.engine.stop(key);wait(self.engine,key,'stopped')
        from mitmproxy.io import FlowReader
        with (self.engine.store.folder(key)/'originals/flows.mitm').open('rb') as f:flows=list(FlowReader(f).stream())
        self.assertEqual(flows[0].request.content,binary)
        self.assertTrue(self.engine.store.records(key,type='script-log')['total'])
    def test_live_rules_and_script_toggle(self):
        import requests
        key,p=self.start(captureFilter={'method':['GET','POST'],'rule':['*/keep','*/two'],'ruleType':0},script='function handleResponse(r){r.StatusCode=202;return r}',scriptFormat='sniffmaster',scriptEnabled=False)
        base=f'http://127.0.0.1:{self.http.server_port}';proxy={'http':f'http://127.0.0.1:{p}'}
        self.assertEqual(requests.get(base+'/keep',proxies=proxy,timeout=8).status_code,200)
        result=self.engine.capture_command(key,{'params':{'scriptEnabled':True,'captureFilter':{'method':['GET'],'rule':['/(keep|two)$'],'ruleType':1}}},'proxy-config')
        self.assertEqual(result['revision'],2)
        self.assertEqual(requests.get(base+'/two',proxies=proxy,timeout=8).status_code,202)
        self.assertEqual(requests.get(base+'/drop',proxies=proxy,timeout=8).status_code,200)
        with self.assertRaises(ValueError):self.engine.capture_command(key,{'params':{'captureFilter':{'rule':['['],'ruleType':1}}},'proxy-config')
        self.assertEqual(requests.get(base+'/keep',proxies=proxy,timeout=8).status_code,202)
        self.engine.capture_command(key,{'params':{'scriptEnabled':False}},'proxy-config')
        self.assertEqual(requests.get(base+'/keep',proxies=proxy,timeout=8).status_code,200)
        self.engine.stop(key);wait(self.engine,key,'stopped')
        self.assertEqual(self.engine.store.records(key,type='http')['total'],4)
    def test_acceptance_pinned_before_live_update(self):
        import requests
        import http.server
        started=threading.Event();release=threading.Event()
        class Slow(http.server.BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):started.set();release.wait(5);self.send_response(200);self.end_headers();self.wfile.write(b'late response')
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Slow);threading.Thread(target=server.serve_forever,daemon=True).start()
        key,p=self.start();results=[]
        def fetch():results.append(requests.get(f'http://127.0.0.1:{server.server_port}/old',proxies={'http':f'http://127.0.0.1:{p}'},timeout=8).content)
        t=threading.Thread(target=fetch);t.start()
        try:
            self.assertTrue(started.wait(5))
            self.engine.capture_command(key,{'params':{'captureFilter':{'rule':['*/new'],'method':[],'ruleType':0}}},'proxy-config')
            release.set();t.join(9);self.assertEqual(results,[b'late response'])
            self.engine.stop(key);wait(self.engine,key,'stopped');self.assertEqual(self.engine.store.records(key,type='http')['total'],1)
        finally:release.set();t.join(9);server.shutdown();server.server_close()
