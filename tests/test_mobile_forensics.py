import io
from contextlib import contextmanager
from types import SimpleNamespace
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'modules/mobile-forensics/engine'))
from PIL import Image
from mobile import Adb, Engine, stitch, similarity
from video_capture import VideoFrames
from video_fixture import packets


class AdbFailureTests(unittest.TestCase):
    def test_external_process_failures_have_actionable_messages(self):
        with patch('mobile.LocalAdbServer.ensure', return_value=55000), patch('mobile.subprocess.run', side_effect=subprocess.TimeoutExpired('adb', 25)):
            with self.assertRaisesRegex(ValueError, 'ADB 操作超时'): Adb('adb.exe').devices()
        with patch('mobile.LocalAdbServer.ensure', return_value=55000), patch('mobile.subprocess.run', side_effect=OSError('missing dependency')):
            with self.assertRaisesRegex(ValueError, '无法启动 ADB'): Adb('adb.exe').devices()


class FakeAdb:
    binary='fake-adb'
    def spawn(self, serial, *args, **kwargs): return subprocess.Popen([self.binary, '-s', serial, *args], **kwargs)
    def __init__(self): self.calls=[];self.reads=0;self.frames=[Image.new('RGB',(300,600),'white')]
    def devices(self): return [{'serial':'TEST-01','state':'device','model':'Fixture'}]
    def require(self,serial):
        if serial!='TEST-01': raise ValueError('未授权设备')
        return self.devices()[0]
    def screenshot(self,serial):
        self.require(serial); image=self.frames[min(self.reads,len(self.frames)-1)];self.reads+=1
        stream=io.BytesIO();image.save(stream,format='PNG');return stream.getvalue(),image.copy()
    def run(self,serial,*args,**kwargs):
        self.require(serial); self.calls.append(args)
        if args[:3]==('shell','pm','path'): return 'package:/data/app/abc/base.apk\npackage:/data/app/abc/split_config.arm64.apk\n'
        if args[0]=='pull':
            target=Path(args[2])
            if args[1].endswith('.mp4'): target.write_bytes(b'\0\0\0\x18ftypmp42'+b'\0'*80)
            else:
                with zipfile.ZipFile(target,'w') as output: output.writestr('AndroidManifest.xml',b'fixture')
        if args[0]=='uninstall': return 'Success\n'
        if args[:2]==('shell','cat'): return '42'
        return ''


class MobileTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.adb=FakeAdb();self.engine=Engine(self.temp.name,self.adb)
        class Capture:
            @contextmanager
            def acquire(inner,*args): yield SimpleNamespace(video_frames=inner)
            def snapshot(inner,stop):
                raw,image=self.adb.screenshot('TEST-01')
                return raw,image,{'source':'scrcpy-video'}
            def swipe(inner,*args):self.adb.calls.append(('stream','swipe'))
        self.engine.capture=Capture()
    def tearDown(self): self.engine.shutdown();self.temp.cleanup()
    def finish(self,row):
        self.engine.threads[row['id']].join(8);self.assertFalse(self.engine.threads[row['id']].is_alive());return self.engine.job(row['id'])
    def test_screenshot_evidence_hash_and_export(self):
        row=self.finish(self.engine.start({'serial':'TEST-01','kind':'screenshot'}))
        self.assertEqual(row['status'],'done');self.assertEqual(len(row['artifacts']),1)
        import hashlib
        path=self.engine.path(row['id'])/row['artifacts'][0]['path']
        self.assertEqual(row['artifacts'][0]['sha256'],hashlib.sha256(path.read_bytes()).hexdigest())
        with zipfile.ZipFile(self.engine.export(row['id'])) as archive:
            self.assertIn('manifest.json',archive.namelist());self.assertIn('originals/screen-0001.png',archive.namelist())
    def test_duplicate_detection_stops_before_count(self):
        row=self.finish(self.engine.start({'serial':'TEST-01','kind':'scroll','count':30,'duplicateLimit':2,'interval':.4}))
        self.assertEqual(row['status'],'done');self.assertEqual(row['count'],1);self.assertEqual(self.adb.reads,3)
        self.assertEqual(sum(args==('stream','swipe') for args in self.adb.calls),2)
    def test_cancel_preserves_evidence_and_blocks_second_job(self):
        row=self.engine.start({'serial':'TEST-01','kind':'scroll','interval':2})
        with self.assertRaises(ValueError): self.engine.start({'serial':'TEST-01'})
        time.sleep(.15);self.engine.stop(row['id']);saved=self.finish(row)
        self.assertEqual(saved['status'],'cancelled');self.assertTrue((self.engine.path(row['id'])/'manifest.json').exists())
    def test_bad_crop_is_explicit_error(self):
        row=self.finish(self.engine.start({'serial':'TEST-01','cropTop':599}))
        self.assertEqual(row['status'],'error');self.assertIn('裁剪',row['message'])
    def test_split_apk_export(self):
        row=self.finish(self.engine.start({'serial':'TEST-01','kind':'export_apps','packages':['org.example.demo']}))
        self.assertEqual(row['status'],'done');self.assertEqual(len(row['artifacts']),2)
        self.assertEqual(row['artifacts'][1]['devicePath'],'/data/app/abc/split_config.arm64.apk')
    def test_uninstall_requires_exact_confirmation_and_no_job(self):
        with self.assertRaises(ValueError): self.engine.uninstall('TEST-01','org.demo.app','yes')
        with self.assertRaises(ValueError): self.engine.uninstall('TEST-01','org.demo;id','org.demo;id')
        self.assertFalse(self.adb.calls)
        self.engine.uninstall('TEST-01','org.demo.app','org.demo.app')
        self.assertEqual(self.adb.calls,[('uninstall','org.demo.app')])
    def test_device_and_path_validation(self):
        for options in [{'serial':'other'},{'serial':'TEST-01','count':301},{'serial':'TEST-01','interval':float('nan')},{'serial':'TEST-01','kind':'export_apps','packages':[';rm']}]:
            with self.assertRaises(ValueError): self.engine.start(options)
        with self.assertRaises(ValueError): self.engine.path('../')
    def test_restart_marks_unfinished_interrupted(self):
        path=self.engine.path('a'*32);path.mkdir();(path/'job.json').write_text(json.dumps({'id':'a'*32,'status':'running','createdAt':'x'}))
        fresh=Engine(self.temp.name,self.adb);self.assertEqual(fresh.job('a'*32)['status'],'interrupted')
    def test_overlap_and_uncertain_joins(self):
        # Deterministic textured image: overlap must be measured, not fixed.
        canvas=Image.new('RGB',(96,480));p=canvas.load()
        for y in range(480):
            for x in range(96): p[x,y]=((y*37+x*19)%256,(y*11+x*7)%256,(y*5+x*13)%256)
        out=Path(self.temp.name)/'join.png'; joins=stitch([canvas.crop((0,0,96,300)),canvas.crop((0,180,96,480))],out)
        self.assertEqual(joins[0]['overlapPixels'],120)
        with Image.open(out) as image: self.assertEqual(image.height,480)
        joins=stitch([Image.new('RGB',(96,300),'black'),Image.new('RGB',(96,300),'white')],out)
        self.assertTrue(joins[0]['needsReview'])
        with Image.open(out) as image: self.assertEqual(image.height,612)
    def test_record_uses_pc_stream_until_explicit_stop_without_phone_recording(self):
        frames=VideoFrames()
        for packet in packets():frames.feed(packet)
        @contextmanager
        def acquire(*args):yield SimpleNamespace(video_frames=frames)
        self.engine.capture.acquire=acquire
        row=self.engine.start({'serial':'TEST-01','kind':'record'})
        self.assertEqual(row['options']['duration'],0)
        time.sleep(.2);self.assertTrue(self.engine.threads[row['id']].is_alive())
        self.engine.stop(row['id']);row=self.finish(row)
        self.assertEqual(row['status'],'done');self.assertEqual(row['artifacts'][0]['kind'],'recording')
        self.assertTrue(row['artifacts'][0]['computerRecorded']);self.assertEqual(self.adb.calls,[])
        import av
        with av.open(str(self.engine.path(row['id'])/row['artifacts'][0]['path'])) as container:
            self.assertEqual(len(list(container.decode(video=0))),12)
    def test_record_keeps_job_open_through_disconnect_then_saves_new_part(self):
        sources=[VideoFrames(),VideoFrames()]
        for source in sources:
            for packet in packets():source.feed(packet)
        sources[0].close();acquired=[]
        @contextmanager
        def acquire(*args):
            source=sources[min(len(acquired),1)];acquired.append(source)
            yield SimpleNamespace(video_frames=source)
        self.engine.capture.acquire=acquire
        row=self.engine.start({'serial':'TEST-01','kind':'record'})
        deadline=time.monotonic()+5
        while time.monotonic()<deadline and len(acquired)<2:time.sleep(.05)
        self.assertGreaterEqual(len(acquired),2);self.assertTrue(self.engine.threads[row['id']].is_alive())
        self.engine.stop(row['id']);saved=self.finish(row)
        self.assertEqual(saved['status'],'done');self.assertEqual(len(saved['artifacts']),2)
        self.assertIn('中断',(self.engine.path(row['id'])/'activity.jsonl').read_text(encoding='utf8'))
        self.assertEqual(self.adb.calls,[])

if __name__=='__main__': unittest.main()
