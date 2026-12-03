import asyncio,json,pathlib,queue,sys,tempfile,threading,types,unittest
from unittest.mock import AsyncMock,patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'engine'))
from inspector_bridge import RawBridge,feed,save_export,validate_message,capture_full_ios
from storage import Store

class Bridge(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(self.temp.name)
        self.key=self.store.create('inspector',{'inspectorMode':'full','platform':'ios','device':'TEST','systemVersion':'18.4'})['id'];self.store.save(self.key,state='running')
        self.c=types.SimpleNamespace(store=self.store,key=self.key,config=self.store.get(self.key)['config'],stop=threading.Event(),commands=queue.Queue())
        self.c.append=lambda value:self.store.append(self.key,value)
        async def wait():
            while not self.c.stop.is_set():await asyncio.sleep(.01)
        self.c.wait=wait
    def tearDown(self):self.temp.cleanup()
    async def test_target_envelopes_cursor_isolation_and_reattach(self):
        connect,disconnect,send=AsyncMock(),AsyncMock(),AsyncMock();bridge=RawBridge(self.c,connect,disconnect,send)
        channel=(await bridge.execute({'action':'attach'}))['channel']
        command={'id':9,'method':'Target.sendMessageToTarget','params':{'targetId':'page-a','message':json.dumps({'id':3,'method':'Timeline.start','params':{}})}}
        await bridge.execute({'action':'send','channel':channel,'message':command});send.assert_awaited_once_with(channel,command)
        messages=[{'method':'Target.targetCreated','params':{'targetInfo':{'targetId':'page-a','type':'page'}}},{'id':9,'result':{}},{'method':'Target.dispatchMessageFromTarget','params':{'targetId':'page-a','message':json.dumps({'id':3,'error':{'code':-32601,'message':'unsupported'}})}},{'method':'Target.dispatchMessageFromTarget','params':{'targetId':'page-a','message':json.dumps({'method':'Memory.trackingUpdate','params':{'event':{'timestamp':1,'categories':[]}}})}}]
        for value in messages:bridge.receive(channel,value)
        found=feed(self.store,self.key,channel);self.assertEqual(found['messages'],messages);self.assertFalse(feed(self.store,self.key,channel,found['cursor'])['messages'])
        self.assertEqual(self.store.records(self.key,type='inspector-event',event='Memory.trackingUpdate')['total'],1)
        next_channel=(await bridge.execute({'action':'attach'}))['channel'];disconnect.assert_awaited_once_with(channel)
        with self.assertRaises(ValueError):await bridge.execute({'action':'send','channel':channel,'message':command})
        bridge.receive(channel,{'id':99,'result':{}});self.assertFalse(feed(self.store,self.key,next_channel)['messages'])
        self.store.save(self.key,state='failed',error='cable removed');self.assertEqual(feed(self.store,self.key,channel)['error'],'cable removed')
    async def test_usb_receive_hook_and_disconnect_cleanup(self):
        svc=types.SimpleNamespace(receive_handlers={'_rpc_applicationSentData:':AsyncMock()},setup_inspector_socket=AsyncMock(),teardown_inspector_socket=AsyncMock(),send_socket_data=AsyncMock())
        from pymobiledevice3.services.webinspector import Page,WirTypes,ApplicationPage,Application,AutomationAvailability
        page=ApplicationPage(Application('app','org.fixture',1,'Fixture',AutomationAvailability.AVAILABLE,1,False,True),Page(8,WirTypes.WEB,web_title='Fixture'))
        with patch('inspector_bridge.event') as out:
            task=asyncio.create_task(capture_full_ios(self.c,svc,page));self.c.commands.put({'command':'inspector-wire','params':{'action':'attach'},'requestId':'req'})
            for _ in range(100):
                if svc.setup_inspector_socket.await_count:break
                await asyncio.sleep(.01)
            channel=svc.setup_inspector_socket.call_args.args[0]
            response={'method':'Target.targetCreated','params':{'targetInfo':{'targetId':'real-wire-shape','type':'page'}}}
            await svc.receive_handlers['_rpc_applicationSentData:']({'WIRDestinationKey':channel,'WIRMessageDataKey':json.dumps(response)})
            self.assertEqual(feed(self.store,self.key,channel)['messages'],[response]);svc.on_connection_lost()
            with self.assertRaises(ConnectionError):await task
            svc.teardown_inspector_socket.assert_awaited_once_with(channel,'app',8)
    def test_validation_and_export_never_use_remote_paths(self):
        for value in [{'id':True,'method':'Heap.snapshot'},{'id':1,'method':'x.y','params':[]},{'id':1,'method':'Target.sendMessageToTarget','params':{'message':'no json'}}]:
            with self.assertRaises(ValueError):validate_message(value)
        data=save_export(self.store,self.key,{'url':'../../outside.har','content':'{"log":{"entries":[]}}'})
        file=self.store.folder(self.key)/data['file'];self.assertTrue(file.is_file());self.assertTrue(file.resolve().is_relative_to(self.store.folder(self.key)))
        self.assertEqual(file.read_text(),' {"log":{"entries":[]}}'.strip())
        with self.assertRaises(ValueError):save_export(self.store,self.key,{'content':'!','base64Encoded':True})

if __name__=='__main__':unittest.main()
