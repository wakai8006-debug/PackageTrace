import base64,gzip,http.server,json,os,pathlib,socket,ssl,subprocess,sys,tempfile,threading,time,unittest,uuid
ENGINE=pathlib.Path(__file__).resolve().parents[1]/'engine';sys.path.insert(0,str(ENGINE))
from engine import Engine
import authority

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_GET(self):
        data=b'PackageTrace fixture';code=200
        self.send_response(302 if self.path=='/redirect' else 200)
        if self.path=='/gzip':data=gzip.compress(data);self.send_header('Content-Encoding','gzip')
        if self.path=='/redirect':self.send_header('Location','/hello')
        self.send_header('Content-Type','text/plain');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def do_POST(self):
        data=self.rfile.read(int(self.headers.get('Content-Length',0)))
        self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)

def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def wait(engine,key,state,timeout=20):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        item=engine.store.get(key)
        if item['state']==state:return item
        if item['state']=='failed':raise AssertionError(item)
        time.sleep(.1)
    raise AssertionError(engine.store.get(key))

class Integration(unittest.TestCase):
    def setUp(self):
        if os.environ.get('NETWORK_TEST_EXE'):
            import engine
            engine.command=lambda:[os.environ['NETWORK_TEST_EXE']]
        self.temp=tempfile.TemporaryDirectory(prefix='package-network-test-');self.root=pathlib.Path(self.temp.name);self.engine=Engine(self.root)
        self.http=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=self.http.serve_forever,daemon=True).start()
    def tearDown(self):
        self.engine.shutdown();self.http.shutdown();self.http.server_close();self.temp.cleanup()
    def start(self,**extra):
        p=port();item=self.engine.start({'kind':'proxy','port':p,**extra});wait(self.engine,item['id'],'running');return item['id'],p
    def test_http_script_gzip_export(self):
        import requests
        key,p=self.start(script='function handleRequest(x){if(x.method==="POST")x.body="changed";return x} function handleResponse(x){return x}')
        proxy={'http':f'http://127.0.0.1:{p}'};base=f'http://127.0.0.1:{self.http.server_port}'
        self.assertEqual(requests.get(base+'/gzip',proxies=proxy,timeout=8).text,'PackageTrace fixture')
        self.assertEqual(requests.post(base+'/post',data='original',proxies=proxy,timeout=8).text,'changed')
        self.assertEqual(requests.get(base+'/redirect',proxies=proxy,timeout=8).status_code,200)
        self.engine.stop(key);wait(self.engine,key,'stopped')
        har=json.loads(self.engine.store.export_har(key).read_text('utf-8'));self.assertEqual(len(har['log']['entries']),4)
        self.assertEqual(base64.b64decode(har['log']['entries'][0]['response']['content']['text']),b'PackageTrace fixture')
        from mitmproxy.io import FlowReader
        with (self.engine.store.folder(key)/'originals/flows.mitm').open('rb') as f:flows=list(FlowReader(f).stream())
        post=next(x for x in flows if x.request.method=='POST');self.assertEqual(post.request.content,b'original')
        self.assertFalse(any((self.engine.store.folder(key)/'active-authority').iterdir()))
        with self.assertRaises(OSError):socket.create_connection(('127.0.0.1',p),.3)
        manifest=self.engine.store.manifest(key);self.assertTrue(any(x['path']=='originals/events.jsonl' for x in manifest['files']))
        record=self.engine.store.records(key)['items'][0];self.engine.store.exclude(key,[record['id']]);self.assertEqual(self.engine.store.records(key,include_excluded=True)['total'],self.engine.store.records(key)['total']+1)
    def test_https_ip_and_untrusted_upstream(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes,serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        import datetime,ipaddress,requests
        k=rsa.generate_private_key(public_exponent=65537,key_size=2048);name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'test')]);now=datetime.datetime.now(datetime.timezone.utc)
        cert=x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key()).serial_number(1).not_valid_before(now-datetime.timedelta(minutes=5)).not_valid_after(now+datetime.timedelta(days=1)).add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]),False).add_extension(x509.BasicConstraints(ca=True,path_length=None),True).sign(k,hashes.SHA256())
        ca=self.root/'test.pem';ca.write_bytes(cert.public_bytes(serialization.Encoding.PEM));private=self.root/'test.key';private.write_bytes(k.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler);ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(ca,private);server.socket=ctx.wrap_socket(server.socket,server_side=True);threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            key,p=self.start();url=f'https://127.0.0.1:{server.server_port}/hello';proxy={'https':f'http://127.0.0.1:{p}'}
            result=requests.get(url,proxies=proxy,verify=str(authority.ensure(self.root)),timeout=8);self.assertEqual(result.status_code,502)
            self.engine.stop(key);wait(self.engine,key,'stopped');upload=uuid.uuid4().hex;(self.root/'uploads').mkdir();(self.root/'uploads'/upload).write_bytes(ca.read_bytes())
            key,p=self.start(upstreamCA=upload);proxy={'https':f'http://127.0.0.1:{p}'}
            self.assertEqual(requests.get(url,proxies=proxy,verify=str(authority.ensure(self.root)),timeout=8).text,'PackageTrace fixture')
            # Injection is restricted to this test's own freshly spawned client process.
            code='import ssl,urllib.request,sys,os;print(os.getpid(),flush=True);sys.stdin.readline();print([urllib.request.urlopen(sys.argv[1],context=ssl._create_unverified_context()).read() for _ in range(2)],flush=True);sys.stdin.readline()'
            client=subprocess.Popen([sys.executable,'-u','-c',code,url],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                target_pid=int(client.stdout.readline().strip())
                capture=self.engine.start({'kind':'tls','device':'local','pid':target_pid});tlskey=capture['id'];wait(self.engine,tlskey,'running')
                client.stdin.write('\n');client.stdin.flush();self.assertIn('PackageTrace fixture',client.stdout.readline())
                deadline=time.monotonic()+4
                while time.monotonic()<deadline:
                    rows=self.engine.store.records(tlskey,limit=300)['items']
                    if any(r['type']=='tls' and b'PackageTrace fixture' in self.engine.store.file(tlskey,r['data']['bodyFile']).read_bytes() for r in rows):break
                    time.sleep(.1)
                self.engine.stop(tlskey);wait(self.engine,tlskey,'stopped')
                records=self.engine.store.records(tlskey,limit=300)['items'];bodies=[self.engine.store.file(tlskey,r['data']['bodyFile']).read_bytes() for r in records if r['type']=='tls']
                self.assertTrue(any(b'PackageTrace fixture' in x for x in bodies),repr(records)[:6000])
                self.assertTrue(any(r['data'].get('direction')=='write' for r in records if r['type']=='tls'))
                chunks=[r['data'] for r in records if r['type']=='tls']
                self.assertTrue(all(v.get('addressStatus')=='resolved' for v in chunks),repr(chunks)[:3000])
                self.assertGreaterEqual(len({v['connectionId'] for v in chunks}),2)
                for v in chunks:
                    self.assertEqual(v['remoteAddress'],'127.0.0.1');self.assertEqual(v['remotePort'],server.server_port)
                    self.assertGreater(v['localPort'],0)
                    self.assertEqual(v['sourcePort'] if v['direction']=='read' else v['destinationPort'],server.server_port)
                    self.assertIn('SSL_get_',v['addressSource'])
            finally:
                client.stdin.close();client.wait(timeout=5);client.stdout.close();client.stderr.close()
        finally:server.shutdown();server.server_close()
    def test_failure_and_isolation(self):
        import requests
        a=authority.ensure(self.root);other=self.root/'other';other.mkdir();b=authority.ensure(other);self.assertNotEqual(a.read_bytes(),b.read_bytes())
        key,p=self.start(urlFilter='*/keep')
        base=f'http://127.0.0.1:{self.http.server_port}';proxies={'http':f'http://127.0.0.1:{p}'}
        requests.get(base+'/skip',proxies=proxies,timeout=8);requests.get(base+'/keep',proxies=proxies,timeout=8)
        self.engine.stop(key);wait(self.engine,key,'stopped');self.assertEqual(self.engine.store.records(key)['total'],1)
        with self.assertRaises(ValueError):self.engine.store.folder('../other')
        with self.assertRaises(ValueError):self.engine.store.file(key,'../../authority/private.dpapi')
        with self.assertRaises(ValueError):self.engine.start({'kind':'proxy','listenHost':'8.8.8.8'})
        # Invalid scripts now fail before opening a listener or creating a task.
        with self.assertRaises(ValueError):self.engine.start({'kind':'proxy','port':port(),'script':'while(true){}'})
    def test_script_scope_preserves_binary_requests(self):
        import requests
        from record_view import body_bytes
        key,p=self.start(script='function handleRequest(x){x.body="changed";return x}',scriptUrlFilter='*/rewrite')
        base=f'http://127.0.0.1:{self.http.server_port}';proxies={'http':f'http://127.0.0.1:{p}'};binary=b'\xff\x00\xfe\x80\r\n'
        self.assertEqual(requests.post(base+'/binary',data=binary,proxies=proxies,timeout=8).content,binary)
        self.assertEqual(requests.post(base+'/rewrite',data=binary,proxies=proxies,timeout=8).content,b'changed')
        self.engine.stop(key);wait(self.engine,key,'stopped')
        rows=self.engine.store.records(key,type='http',sort='id',direction='asc')['items']
        self.assertEqual(body_bytes(rows[0]['data'],'request'),binary);self.assertFalse(rows[0]['data']['har']['_modified'])
        self.assertEqual(body_bytes(rows[1]['data'],'request'),b'changed');self.assertTrue(rows[1]['data']['har']['_modified'])

class Protocols(unittest.TestCase):
    def test_packet_bytes_and_metadata(self):
        import asyncio,io,dpkt
        from types import SimpleNamespace
        from devices import packet_summary
        from pymobiledevice3.services.pcapd import PcapdService
        from pcapng import FileScanner
        from pcapng.blocks import EnhancedPacket
        udp=dpkt.udp.UDP(sport=1234,dport=443,data=b'fixture');udp.ulen=len(udp)
        ip=dpkt.ip.IP(src=socket.inet_aton('192.0.2.1'),dst=socket.inet_aton('192.0.2.2'),p=17,data=udp);ip.len=len(ip)
        raw=bytes(dpkt.ethernet.Ethernet(src=b'\x01'*6,dst=b'\x02'*6,type=0x800,data=ip))
        packet=SimpleNamespace(pid=42,comm='fixture',interface_name='en0',data=raw,timestamp=1720000000.,epid=42,ecomm='fixture',svc=0)
        summary=packet_summary(packet);self.assertEqual(summary['destinationPort'],443);self.assertEqual(summary['source'],'192.0.2.1')
        service=PcapdService.__new__(PcapdService);service.lockdown=SimpleNamespace(product_version='test')
        async def packets():yield packet
        out=io.BytesIO();asyncio.run(service.write_to_pcap(out,packets()));out.seek(0)
        records=[b for b in FileScanner(out) if isinstance(b,EnhancedPacket)];self.assertEqual(records[0].packet_data,raw)
    def test_har_fragments_are_isolated(self):
        from diagnostics import HarEvents
        output=[];p=HarEvents(output.append)
        def feed(pid,msg):p.feed({'pid':pid,'thread_id':1,'label':{'category':'HAR'},'message':msg})
        a=json.dumps({'request':{'url':'https://one/'},'response':{'status':200}})
        b=json.dumps({'request':{'url':'https://two/'},'response':{'status':201}})
        feed(1,'<incomplete>'+a[:25]);feed(2,'<incomplete>'+b[:20]);feed(1,a[25:]);feed(2,b[20:])
        self.assertEqual([v['har']['request']['url'] for v in output],['https://one/','https://two/'])
        feed(3,'<incomplete>{');p.finish();self.assertEqual(output[-1]['type'],'gap')

if __name__=='__main__':unittest.main(verbosity=2)
