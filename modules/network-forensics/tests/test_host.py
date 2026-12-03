import json,os,pathlib,queue,secrets,subprocess,sys,tempfile,threading,time,unittest
import requests
ROOT=pathlib.Path(__file__).resolve().parents[3]

class HostBoundary(unittest.TestCase):
    def test_operation_protocol_is_utf8_even_with_legacy_locale(self):
        configured=os.environ.get('NETWORK_TEST_EXE')
        command=[configured] if configured else [sys.executable,str(ROOT/'modules/network-forensics/engine/main.py')]
        with tempfile.TemporaryDirectory(prefix='network-中文-') as root:
            env=dict(os.environ,PYTHONUTF8='0',PYTHONIOENCODING='gb18030')
            result=subprocess.run(command+['--operation','not-an-operation'],input=json.dumps({'root':root,'payload':{}},ensure_ascii=False).encode('utf-8'),capture_output=True,env=env,creationflags=0x08000000,timeout=20)
            value=json.loads(result.stdout.decode('utf-8'))
            self.assertEqual(result.returncode,0);self.assertFalse(value['ok']);self.assertEqual(value['error'],'ValueError: 未知接口')
    def test_protocol_auth_and_shutdown(self):
        with tempfile.TemporaryDirectory(prefix='network-host-中文-') as root:
            configured=os.environ.get('NETWORK_TEST_EXE')
            command=[configured] if configured else [sys.executable,'-X','utf8',str(ROOT/'modules/network-forensics/engine/main.py')]
            env=dict(os.environ,PYTHONPATH=str(ROOT/'sdk/python_runtime'),PYTHONUTF8='1')
            proc=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',env=env,creationflags=0x08000000)
            token=secrets.token_hex(32);lines=queue.Queue();errors=[]
            threading.Thread(target=lambda:[lines.put(s) for s in proc.stdout],daemon=True).start()
            threading.Thread(target=lambda:[errors.append(s) for s in proc.stderr],daemon=True).start()
            try:
                proc.stdin.write(json.dumps({'dataRoot':root,'token':token},ensure_ascii=False)+'\n');proc.stdin.flush()
                try:ready=json.loads(lines.get(timeout=25))
                except queue.Empty:self.fail('Worker startup failed: '+''.join(errors)[-2500:])
                origin=ready['origin'];headers={'X-PackageTrace-Token':token}
                self.assertEqual(ready['moduleId'],'network.forensics')
                self.assertEqual(requests.get(origin+'/api/module').status_code,403)
                self.assertEqual(requests.get(origin+'/api/module',headers={**headers,'Origin':'http://evil.invalid'}).status_code,403)
                self.assertEqual(requests.get(origin+'/api/module',headers={**headers,'Host':'evil.invalid'}).status_code,403)
                r=requests.get(origin+'/api/network/status',headers=headers);self.assertEqual(r.status_code,200);self.assertTrue(all(r.json()['dependencies'].values()))
                self.assertEqual(pathlib.Path(r.json()['dataRoot']).resolve(),pathlib.Path(root).resolve())
                page=requests.get(origin+'/',headers=headers);self.assertEqual(page.status_code,200);self.assertIn('enhancements.js',page.text)
                denied=requests.post(origin+'/api/network/device-operation',headers=headers,json={'operation':'uninstall','device':'fake123456','target':'com.example'});self.assertEqual(denied.status_code,422)
                self.assertEqual(requests.post(origin+'/api/network/sessions',headers=headers,json={'kind':'tls','pid':0}).status_code,422)
                proc.stdin.close();self.assertEqual(proc.wait(timeout=18),0)
                self.assertEqual(list(pathlib.Path(root).glob('sessions/*')),[])
            finally:
                if proc.poll() is None:proc.kill();proc.wait()
                if not proc.stdin.closed:proc.stdin.close()
                proc.stdout.close();proc.stderr.close()

if __name__=='__main__':unittest.main(verbosity=2)
