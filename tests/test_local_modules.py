"""Real child-process HTTP tests with synthetic data and no Telegram/device access."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parent.parent

class LocalModulesTests(unittest.TestCase):
    def check_module(self,folder,identifier):
        with tempfile.TemporaryDirectory(prefix='包迹-fixture-') as data:
            module=Path(os.environ.get('PACKAGETRACE_DELIVERY',str(ROOT)))/'modules'/folder
            env=dict(os.environ, PYTHONPATH=str(ROOT/'sdk/python_runtime')+os.pathsep+str(module/'engine'),PYTHONUTF8='1')
            executable=module/'runtime'/('TelegramForensics.Worker.exe' if folder.startswith('telegram') else 'MobileForensics.Worker.exe')
            command=[str(executable)] if os.environ.get('PACKAGETRACE_TEST_PACKAGED')=='1' else [sys.executable,'-X','utf8',str(module/'engine/main.py')]
            proc=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace',env=env,creationflags=0x08000000 if os.name=='nt' else 0)
            errors=[];threading.Thread(target=lambda:errors.extend(proc.stderr.readlines()),daemon=True).start()
            try:
                token='test-token-'+'a'*48;proc.stdin.write(json.dumps({'token':token,'dataRoot':data})+'\n');proc.stdin.flush()
                line=proc.stdout.readline()
                self.assertTrue(line,''.join(errors));ready=json.loads(line);self.assertEqual(ready['moduleId'],identifier);origin=ready['origin']
                def request(path,body=None,headers=None):
                    h={'X-PackageTrace-Token':token,**(headers or {})}
                    if isinstance(body,dict):h['Content-Type']='application/json';body=json.dumps(body).encode()
                    return urllib.request.urlopen(urllib.request.Request(origin+path,data=body,headers=h),timeout=10)
                self.assertIn('127.0.0.1',origin)
                self.assertTrue(json.load(request('/api/module'))['local'])
                with self.assertRaises(urllib.error.HTTPError) as ctx: request('/api/module',headers={'X-PackageTrace-Token':'wrong'})
                self.assertEqual(ctx.exception.code,403)
                with self.assertRaises(urllib.error.HTTPError): request('/api/module',headers={'Origin':'https://foreign.invalid'})
                with self.assertRaises(urllib.error.HTTPError): request('/api/module',headers={'Host':'foreign.invalid'})
                self.assertEqual(request('/index.html').status,200)
                if folder.startswith('telegram'):
                    ocr=json.load(request('/api/local/connection'))
                    self.assertTrue(ocr['ocrAvailable'],ocr)
                    self.assertEqual(ocr['ocr']['source'],'bundled')
                    self.assertEqual(ocr['ocr']['languages'],['chi_sim','chi_tra','eng'])
                    config=json.load(request('/api/local/connection',{'apiId':'1234','apiHash':'a'*32,'proxy':'socks5://127.0.0.1:9999'}))
                    self.assertTrue(config['hasApiHash']);self.assertNotIn('apiHash',config)
                    self.assertNotIn(b'aaaaaaaa', (Path(data)/'connection.dpapi').read_bytes())
                    request('/api/local/connection',{'apiId':'','apiHash':'','proxy':''}).close()
                    self.assertEqual(json.load(request('/api/tg/accounts')),[])
                    body='case_id=local-test&title=Desktop'
                    saved=json.load(request('/api/tg/cases',body.encode(),{'Content-Type':'application/x-www-form-urlencoded'}))
                    self.assertEqual(saved['case_id'],'local-test');self.assertTrue(Path(saved['root']).resolve().is_relative_to(Path(data).resolve()),saved['root'])
                    self.assertTrue(json.load(request('/api/tg/cases')))
                    self.assertEqual(json.load(request('/api/tg/jobs')),[])
                    # A synthetic local acquisition exercises OCR in the actual worker,
                    # including frozen/PyInstaller DLL lookup and Chinese file paths.
                    from PIL import Image, ImageDraw, ImageFont
                    archive=(Path(data)/'tg_accounts').resolve()
                    account={'name':'ocr-fixture','account_id':'ocr-fixture','case_id':'local-test','acquisitions':[]}
                    (archive/'registry.json').write_text(json.dumps({'ocr-fixture':account}),encoding='utf-8')
                    acq=Path(saved['root'])/'accounts/ocr-fixture/acquisitions/ocr1'
                    (acq/'media').mkdir(parents=True,exist_ok=True)
                    file=acq/'media/样本 image.png'
                    image=Image.new('RGB',(1000,160),'white')
                    ImageDraw.Draw(image).text((30,30),'Invoice 20261001',font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',44),fill='black')
                    image.save(file)
                    result={'acquisition_id':'ocr1','status':'done','stats':{'dialogs':1,'messages':1,'media':1},'dialogs':[{'id':1,'name':'test','messages':[{'id':1,'text':'','media_file':file.relative_to(archive).as_posix()}]}]}
                    original=json.dumps(result).encode();(acq/'result.json').write_bytes(original)
                    built=json.load(request('/api/tg/ocr/ocr-fixture',{}))
                    self.assertEqual(built['items'],1,built)
                    self.assertEqual(built['acquisitions'][0]['errors'],0,built)
                    self.assertEqual(json.load(request('/api/tg/search/ocr-fixture?q=Invoice'))['total'],1)
                    self.assertEqual((acq/'result.json').read_bytes(),original)
                    with self.assertRaises(urllib.error.HTTPError): request('/api/tg/media?p=registry.json')
                    with self.assertRaises(urllib.error.HTTPError): request('/api/path-picker?path=C%3A%2FWindows')
                else:
                    self.assertEqual(json.load(request('/api/mobile/jobs')),[])
                    self.assertIn('adbPath',json.load(request('/api/mobile/status')))
                    self.assertIsNone(json.load(request('/api/mobile/mirror'))['session'])
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        request('/api/mobile/mirror/unknown/stream',headers={'X-PackageTrace-Token':'wrong'})
                    self.assertEqual(ctx.exception.code,403)
                    with self.assertRaises(urllib.error.HTTPError) as ctx: request('/api/mobile/mirror/unknown/control',{'type':'key','key':'home'})
                    self.assertEqual(ctx.exception.code,422)
                    with self.assertRaises(urllib.error.HTTPError):request('/api/mobile/file/bad/../settings.json')
            finally:
                proc.stdin.close()
                try: proc.wait(timeout=20)
                except subprocess.TimeoutExpired: proc.kill();proc.wait();self.fail('Module did not stop after host stdin closed')
                proc.stdout.close();proc.stderr.close()
            self.assertEqual(proc.returncode,0,''.join(errors))
    def test_telegram_local_lifecycle(self):self.check_module('telegram-forensics','telegram.forensics')
    def test_mobile_local_lifecycle(self):self.check_module('mobile-forensics','mobile.forensics')

if __name__=='__main__':unittest.main()
