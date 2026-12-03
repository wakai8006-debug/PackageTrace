import base64,json,pathlib,sys,tempfile,unittest
ENGINE=pathlib.Path(__file__).resolve().parents[1]/'engine';sys.path.insert(0,str(ENGINE))
from storage import Store
from record_view import body_bytes
from diagnostics import selected_pids,matches_pid

class NativeWorkbench(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(self.temp.name)
        self.key=self.store.create('proxy',{})['id']
    def tearDown(self):self.temp.cleanup()
    def test_filters_sort_decoded_search_and_originals(self):
        for code,size in [(404,12),(200,300),(201,5)]:
            self.store.append(self.key,{'type':'http','pid':23,'har':{'request':{'method':'POST','url':'https://fixture.invalid/api'},'response':{'status':code,'content':{'text':base64.b64encode('二进制正文关键字'.encode()).decode(),'encoding':'base64','size':size}}}})
        page=self.store.records(self.key,query='正文关键字',method='POST',status='2xx',sort='size',direction='asc',compact=True)
        self.assertEqual(page['total'],2);self.assertEqual([v['columns']['size'] for v in page['items']],[5,300]);self.assertNotIn('data',page['items'][0])
        self.assertEqual(self.store.records(self.key,group='fixture.invalid',pid=23)['total'],3)
        self.assertEqual(self.store.records(self.key,method="POST' OR 1=1 --")['total'],0)
        with self.assertRaises(ValueError):self.store.records(self.key,sort='id; DROP TABLE records')
        item=self.store.record(self.key,page['items'][0]['id']);original=json.dumps(item['data'])
        self.store.exclude(self.key,[item['id']]);self.assertEqual(json.dumps(self.store.record(self.key,item['id'])['data']),original)
        self.store.restore_view(self.key);self.assertEqual(self.store.records(self.key)['total'],3)
    def test_body_api_is_byte_exact_and_bounded(self):
        from main import factory
        import requests,socket,threading,time,uvicorn
        app,shutdown=factory(self.temp.name)
        raw=bytes(range(256))*300;record={'type':'http','har':{'request':{'_bodyBase64':base64.b64encode(raw).decode()},'response':{'content':{'text':base64.b64encode(raw).decode(),'encoding':'base64'}}}}
        rid=self.store.append(self.key,record);self.assertEqual(body_bytes(record,'request'),raw)
        sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen();port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(app,log_level='critical'));thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        try:
            deadline=time.monotonic()+5
            while not server.started and time.monotonic()<deadline:time.sleep(.01)
            with requests.Session() as client:
                path=f'http://127.0.0.1:{port}/api/network/sessions/{self.key}'
                self.assertEqual(client.get(path+f'/body/{rid}?side=request').content,raw)
                response=client.get(path+f'/body-view/{rid}?offset=65536').json()
                self.assertEqual(base64.b64decode(response['base64']),raw[65536:]);self.assertFalse(response['hasMore'])
                self.assertEqual(client.get(path+f'/body-view/{rid}?offset=-1').status_code,422)
                self.assertEqual(client.get(path+'/records/999').status_code,404)
                self.assertEqual(client.get(path+'/records?sort=invalid').status_code,422)
                bad={'rules':[{'field':'url','op':'regex','value':'['}]}
                response=client.get(path+'/records',params={'advanced':json.dumps(bad)})
                self.assertEqual(response.status_code,422);self.assertIn('正则表达式无效',response.json()['detail'])
        finally:server.should_exit=True;thread.join(5);sock.close();shutdown()
    def test_multi_pid_scope(self):
        self.assertEqual(selected_pids({'diagnosticPid':12}),[12]);self.assertEqual(selected_pids({'diagnosticPids':[12,'13',12]}),[12,13])
        self.assertEqual(selected_pids({}),[])
        for values in [[0],[True],[1.2],list(range(1,7)),['bad']]:
            with self.assertRaises(ValueError):selected_pids({'diagnosticPids':values})
        self.assertTrue(matches_pid({'pid':12},[12,13]));self.assertFalse(matches_pid({'pid':14},[12,13]))
    def test_inspector_redirects_keep_distinct_sources(self):
        from inspector_view import network
        events=[('Network.requestWillBeSent',{'requestId':'r','request':{'method':'GET','url':'https://fixture.invalid/first'}}),('Network.requestWillBeSent',{'requestId':'r','redirectResponse':{'status':302},'request':{'method':'GET','url':'https://fixture.invalid/second'}}),('Network.responseReceived',{'requestId':'r','response':{'status':200}}),('Network.loadingFinished',{'requestId':'r','encodedDataLength':23}),('Network.responseReceived',{'requestId':'partial','response':{'status':204,'url':'https://fixture.invalid/midway'}})]
        for method,params in events:self.store.append(self.key,{'type':'inspector-event','event':{'method':method,'params':params}})
        page=network(self.store,self.key);self.assertEqual(page['total'],3)
        partial,finished,redirect=page['items'];self.assertEqual(partial['state'],'partial');self.assertEqual(finished['response']['status'],200);self.assertEqual(finished['encodedSize'],23)
        self.assertEqual(redirect['state'],'redirect');self.assertNotEqual(redirect['recordId'],finished['recordId']);self.assertEqual(redirect['response']['status'],302)

if __name__=='__main__':unittest.main(verbosity=2)
