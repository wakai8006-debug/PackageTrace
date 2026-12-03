from pathlib import Path
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'modules/mobile-forensics/engine'))
from automation_control import WdaControl, HdcControl, connect


class ControlTests(unittest.TestCase):
    def test_swipe_preserves_context_for_narrow_chat_region_and_direction(self):
        from mirror import Mirror
        from PIL import Image
        recorder=[]
        source=SimpleNamespace(serial='window:fixture',auto_swipe=lambda image,x,start,end,stop:recorder.append((x,start,end)))
        mirror=Mirror(SimpleNamespace(),Path('.'))
        options={'regionTop':.2,'regionBottom':.5,'swipeRatio':.45,'direction':'up'}
        mirror.swipe(source,Image.new('RGB',(400,1000)),options,threading.Event())
        self.assertEqual(recorder[-1],(200,500,290))
        options['direction']='down'
        mirror.swipe(source,Image.new('RGB',(400,1000)),options,threading.Event())
        self.assertEqual(recorder[-1],(200,290,500))

    def test_wda_actual_http_session_coordinate_mapping_and_no_repeated_failed_gesture(self):
        calls=[];size={'width':400,'height':800};fail=[False]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(self):
                value={'os':{'name':'iOS','version':'test'}} if self.path=='/status' else size
                self.send_response(200);self.end_headers();self.wfile.write(json.dumps({'sessionId':'fixture','value':value}).encode())
            def do_POST(self):
                calls.append((self.path,json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                self.send_response(500 if fail[0] else 200);self.end_headers();self.wfile.write(b'{"value":null}')
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            controller=WdaControl({'url':f'http://127.0.0.1:{server.server_port}'})
            info=controller.probe((200,400));self.assertEqual(info['sessionId'],'fixture');self.assertEqual(calls,[])
            stop=threading.Event();controller.swipe((200,400),100,120,320,stop)
            self.assertEqual(calls[0][0],'/session/fixture/wda/dragfromtoforduration')
            self.assertEqual(calls[0][1],{'fromX':200,'toX':200,'fromY':240,'toY':639,'duration':.1})
            stop.set();controller.swipe((200,400),100,120,320,stop);self.assertEqual(len(calls),1)
            stop.clear();fail[0]=True
            with self.assertRaisesRegex(ValueError,'没有重复'):controller.swipe((200,400),100,120,320,stop)
            self.assertEqual(len(calls),2)
            fail[0]=False;size.update(width=800,height=400)
            with self.assertRaises(ValueError):controller.swipe((200,400),100,120,320,stop)
            self.assertEqual(len(calls),2)
        finally:server.shutdown();server.server_close();thread.join()

    def test_wda_only_uses_explicit_local_forward_and_platform_binding(self):
        for address in ['https://example.com','http://localhost:8100/path','http://user:secret@127.0.0.1:8100','file:///anything','http://127.0.0.1:8100?url=x']:
            with self.assertRaises(ValueError): WdaControl({'url':address})
        with self.assertRaisesRegex(ValueError,'同一台'):connect({'kind':'ios-wda'},'ios',(320,640))
        with self.assertRaisesRegex(ValueError,'不匹配'):connect({'kind':'ios-wda','sameDeviceConfirmed':True},'harmony-next',(320,640))

    def test_hdc_pins_target_probes_swipe_and_uses_argument_array(self):
        with tempfile.TemporaryDirectory() as folder:
            binary=Path(folder)/'hdc.exe';binary.write_bytes(b'fixture-not-executed')
            controller=HdcControl({'path':str(binary),'target':'DEVICE_123','width':1080,'height':2400})
            calls=[]
            def run(args,**kwargs):
                calls.append((args,kwargs))
                return subprocess.CompletedProcess(args,0,'DEVICE_123\n' if args[-2:]==['list','targets'] else 'swipe drag click\n','')
            with patch('automation_control.subprocess.run',side_effect=run):
                controller.probe((540,1200));controller.swipe((540,1200),270,360,960,threading.Event())
            self.assertEqual(calls[-1][0],[str(binary.resolve()),'-t','DEVICE_123','shell','uitest','uiInput','swipe','540','720','540','1919','600'])
            self.assertNotIn('shell',calls[-1][1]);self.assertEqual(calls[-1][1]['creationflags'],0x08000000)
            with patch.object(controller,'run',return_value='OTHER_DEVICE'):
                with self.assertRaisesRegex(ValueError,'未连接'):controller.probe((540,1200))
            with self.assertRaises(ValueError):HdcControl({'path':str(binary),'target':'dev; command','width':1080,'height':2400})

    def test_hdc_reports_failed_exit_and_does_not_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            binary=Path(folder)/'hdc.exe';binary.write_bytes(b'fixture')
            controller=HdcControl({'path':str(binary),'target':'DEVICE','width':1080,'height':2400})
            with patch('automation_control.subprocess.run',return_value=subprocess.CompletedProcess([],0,'[Fail] Device not found','')) as run:
                with self.assertRaises(ValueError):controller.swipe((540,1200),270,360,960,threading.Event())
                self.assertEqual(run.call_count,1)
