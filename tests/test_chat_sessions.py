from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import hashlib
import json
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile
import av

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'modules/mobile-forensics/engine'))
from mobile import Engine, atomic_json
from chat_sessions import ChatSessions
from video_capture import VideoFrames
from video_fixture import packets
from test_mobile_forensics import FakeAdb


class FakeCapture:
    def __init__(self): self.sources=[];self.swipes=[];self.held=0
    @contextmanager
    def acquire(self,serial,quality):
        frames=VideoFrames()
        for raw in packets(): frames.feed(raw)
        source=SimpleNamespace(video_frames=frames,read_only=False,quality=quality)
        self.sources.append(source);self.held+=1
        try: yield source
        finally:self.held-=1;frames.close()
    def swipe(self,source,image,options,stop):self.swipes.append(options)


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.engine=Engine(self.tmp.name,FakeAdb())
        self.capture=FakeCapture();self.engine.capture=self.capture;self.chat=ChatSessions(self.engine)
    def tearDown(self):self.chat.shutdown();self.engine.shutdown();self.tmp.cleanup()
    def wait(self,key,predicate,timeout=6):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            row=self.chat.get(key)
            if predicate(row):return row
            time.sleep(.025)
        self.fail('state timeout: '+str(self.chat.get(key)))
    def start(self,**kwargs):
        row=self.chat.start(dict(serial='TEST-01',title='客服聊天',**kwargs));self.key=row['id']
        return self.wait(self.key,lambda r:r['state']=='recording' and len(r['pages'])==1)
    def finish(self):
        self.chat.command(self.key,{'action':'stop'});self.chat.runs[self.key]['thread'].join(6)
        self.assertFalse(self.chat.runs[self.key]['thread'].is_alive());return self.chat.linked(self.key)
    def test_progress_ignores_clock_and_codec_noise_but_keeps_changed_text(self):
        from PIL import Image,ImageDraw,ImageFont
        from chat_sessions import chat_changed
        original=Image.new('RGB',(360,800),'white')
        font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',26)
        ImageDraw.Draw(original).text((20,220),'转账金额 1000 元',font=font,fill='black')
        clock=original.copy();ImageDraw.Draw(clock).rectangle((0,0,360,60),fill='black')
        self.assertFalse(chat_changed(original,clock,{}))
        changed=original.copy();draw=ImageDraw.Draw(changed);draw.rectangle((0,220,360,270),fill='white');draw.text((20,220),'请先提供收款账号',font=font,fill='black')
        self.assertTrue(chat_changed(original,changed,{}))
        self.assertFalse(chat_changed(original,original,{}))
        self.assertFalse(chat_changed(original,original.rotate(90,expand=True),{}))

    def test_external_control_requires_trial_and_failure_keeps_recording(self):
        self.start()
        self.chat.edit(self.key,lambda row:row['device'].update(capabilities={'autoScroll':True,'requiresScrollCheck':True}))
        with self.assertRaisesRegex(ValueError,'试翻一页'):
            self.chat.command(self.key,{'action':'auto'})
        self.chat.command(self.key,{'action':'test-scroll'})
        row=self.wait(self.key,lambda r:len(r['pages'])>=3 and not r['auto'] and not r['turnBusy'])
        self.assertIsNone(row['scrollCheck']);self.assertEqual(row['state'],'recording')
        self.assertEqual(len(self.capture.swipes),1)
        with patch.object(self.capture,'swipe',side_effect=ValueError('fixture control lost')):
            self.chat.command(self.key,{'action':'test-scroll'})
            row=self.wait(self.key,lambda r:any(e['type']=='control-error' for e in r['events']))
            self.assertEqual(row['state'],'recording');self.assertFalse(row['auto'])
        self.finish()

    def test_manual_pages_marks_video_mapping_and_export_preserve_originals(self):
        self.start(caseName='case',appName='<script>alert(1)</script>')
        self.chat.command(self.key,{'action':'mark','label':'收款账号','note':'<img onerror=alert(1)>'})
        self.wait(self.key,lambda r:len(r['marks'])==1)
        row=self.finish();self.assertEqual(row['state'],'ended');self.assertGreaterEqual(len(row['pages']),3)
        self.assertEqual(row['marks'][0]['page'],2)
        self.assertEqual(len({p['sha256'] for p in row['pages']}),1,'identical pages kept independently')
        self.assertEqual(row['pages'][1]['duplicateOf'],1)
        self.assertTrue(all(p.get('video') for p in row['pages']))
        self.assertAlmostEqual(row['pages'][0]['video']['seconds'],.733333,places=5)
        with av.open(str(self.chat.path(self.key)/row['segments'][0]['path'])) as video:
            self.assertEqual(len(list(video.decode(video=0))),12)
        before={p['path']:p['sha256'] for p in row['pages']}
        self.chat.command(self.key,{'action':'review','page':2,'note':'已核对重复话术'})
        self.chat.command(self.key,{'action':'metadata','title':'核对后的会话'})
        with zipfile.ZipFile(self.chat.export(self.key)) as z:
            self.assertIsNone(z.testzip());report=z.read('index.html').decode('utf-8')
            self.assertIn('&lt;script&gt;',report);self.assertNotIn('<script>',report)
            self.assertIn('已核对重复话术',report);self.assertIn('#t=0.733',report)
            for name,digest in json.loads(z.read('checksums.json')).items():self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(),digest)
            for name,digest in before.items():self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(),digest)
        self.assertEqual(self.capture.held,0)
    def test_auto_repeated_screen_pauses_keeps_page_and_recording(self):
        self.start();self.chat.command(self.key,{'action':'auto','limit':20,'direction':'down','top':20,'bottom':80})
        row=self.wait(self.key,lambda r:len(r['pages'])>=2 and not r['auto'] and not r['turnBusy'])
        self.assertEqual(row['state'],'recording');self.assertEqual(len(self.capture.swipes),1)
        self.assertEqual(self.capture.swipes[0]['regionTop'],.2)
        self.assertTrue(any(e['type']=='gap' for e in row['events']))
        self.assertEqual(row['pages'][1]['reason'],'before-scroll')
        self.assertTrue(row['pages'][-1]['issues']);self.finish()
    def test_pause_keeps_video_and_blocks_manual_commands_until_turn_finishes(self):
        self.start();self.chat.command(self.key,{'action':'auto'})
        self.wait(self.key,lambda r:r['turnBusy'])
        with self.assertRaises(ValueError):self.chat.command(self.key,{'action':'mark'})
        self.chat.command(self.key,{'action':'pause'})
        self.wait(self.key,lambda r:not r['turnBusy'])
        self.assertFalse(self.chat.blocked('TEST-01'));self.assertTrue(self.chat.active())
        self.chat.command(self.key,{'action':'page'});self.wait(self.key,lambda r:len(r['pages'])>=3);self.finish()
    def test_disconnect_generations_no_false_video_link_and_auto_does_not_resume(self):
        self.start();self.chat.command(self.key,{'action':'auto'})
        self.capture.sources[0].video_frames.close()
        row=self.wait(self.key,lambda r:len(self.capture.sources)>1 and len(r['pages'])>1,timeout=8)
        self.assertFalse(row['auto']);self.assertTrue(any(e['type']=='gap' for e in row['events']))
        row=self.finish();self.assertGreaterEqual(len(row['segments']),2)
        for page in row['pages']:
            if page.get('video'):
                segment=next(s for s in row['segments'] if s['path']==page['video']['path'])
                self.assertEqual(segment['generation'],page['generation'])
    def test_conflicts_validation_and_no_export_while_active(self):
        self.start()
        for f in [lambda:self.engine.start({'serial':'TEST-01'}),lambda:self.chat.start({'serial':'TEST-01'}),
                  lambda:self.chat.export(self.key),lambda:self.engine.uninstall('TEST-01','org.example.app','org.example.app'),
                  lambda:self.chat.command(self.key,{'action':'auto','top':float('nan')}),
                  lambda:self.chat.command(self.key,{'action':'auto','limit':True})]:
            with self.assertRaises(ValueError):f()
        with self.assertRaises(ValueError):self.chat.path('../other')
        self.finish()
    def test_disk_write_failure_is_fatal_and_preserves_files(self):
        self.start()
        with patch('chat_sessions.Mp4Recorder.feed',side_effect=OSError('磁盘写入失败')):
            self.capture.sources[0].video_frames.feed(packets()[-1])
            row=self.wait(self.key,lambda r:r['state']=='error')
            self.assertIn('磁盘',row['message'])
        self.chat.runs[self.key]['thread'].join(2)
        self.assertTrue((self.chat.path(self.key)/'originals/page-00001.png').exists())
        self.assertTrue((self.chat.path(self.key)/'manifest.json').exists())
    def test_restart_recovers_orphans_marks_incomplete_and_does_not_resume(self):
        row=self.start();self.finish();folder=self.chat.path(self.key)
        row['state']='recording';row['segments']=[]
        atomic_json(folder/'session.json',row)
        fresh=ChatSessions(self.engine);saved=fresh.get(self.key)
        self.assertEqual(saved['state'],'interrupted');self.assertFalse(fresh.active())
        self.assertTrue(saved['segments'][0]['recovered']);self.assertTrue(saved['segments'][0]['incomplete'])
        self.assertTrue(any(p.get('recovered') for p in saved['pages']))
        self.assertIsNone(fresh.linked(self.key)['pages'][0].get('video'))
    def test_immediate_stop_and_shutdown_release_leases(self):
        self.start();self.chat.shutdown()
        row=self.chat.get(self.key);self.assertEqual(row['state'],'ended');self.assertEqual(self.capture.held,0)
        self.assertTrue((self.chat.path(self.key)/'manifest.json').exists())


if __name__=='__main__':unittest.main()
