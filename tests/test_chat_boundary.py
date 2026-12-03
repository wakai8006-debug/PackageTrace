"""Owned synthetic chat frames: no physical devices or user conversations."""
import io
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'modules/mobile-forensics/engine'))
from chat_progress import observe_scroll
from chat_sessions import ChatSessions
from mobile import Engine
from test_chat_sessions import FakeCapture
from test_mobile_forensics import FakeAdb


def document():
    image=Image.new('RGB',(360,2200),'#f6f7fa');draw=ImageDraw.Draw(image)
    rng=np.random.default_rng(31)
    for y in range(10,2160,56):
        x=22 if (y//56)%2 else 125
        draw.rounded_rectangle((x,y,min(345,x+200),y+46),radius=8,fill='#d3e7f5')
        for line in range(3):
            for col in range(14):
                if rng.integers(0,4):draw.rectangle((x+8+col*11,y+8+line*10,x+12+col*11,y+12+line*10),fill='#304868')
    return image


DOC=document()
def screen(offset):
    image=Image.new('RGB',(360,800),'white')
    image.paste(DOC.crop((0,offset,360,offset+560)),(0,120))
    return image


class VisualObservationTests(unittest.TestCase):
    def test_thin_text_sampling_phase_and_repeated_rows_across_qualities(self):
        font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',28)
        doc=Image.new('RGB',(576,4200),'white');draw=ImageDraw.Draw(doc)
        for i,y in enumerate(range(180,4000,87)):
            x=110 if i%3 else 165
            draw.rounded_rectangle((35,y,87,y+51),radius=13,fill=['#3688bb','#66bb88','#eb9c32'][i%3])
            draw.text((x,y+5),f'记录 {i:03} 核对消息 '+('正文' if i%2 else '已保存'),font=font,fill='#111111')
            draw.line((35,y+72,536,y+72),fill='#f6f6f6')
        def frame(offset,quality):
            image=doc.crop((0,offset,576,1280+offset))
            header=ImageDraw.Draw(image);header.rectangle((0,0,576,148),fill='white')
            header.text((250,72),'会话',font=font,fill='black')
            return image.resize((round(576*quality/1280),quality),Image.Resampling.BILINEAR)
        for quality in (720,1280,1920):
            for shift in (20,137,528):
                with self.subTest(quality=quality,shift=shift):
                    a,b=frame(0,quality),frame(shift,quality)
                    if quality==720 and shift==20:
                        # Nearly identical repeated rows at low resolution have
                        # competing alignments. Retain uncertainty, never guess
                        # the opposite direction or call this a static endpoint.
                        self.assertEqual(observe_scroll(a,b,{'direction':'up'}),'changed')
                        self.assertEqual(observe_scroll(a,b,{'direction':'down'}),'changed')
                        continue
                    self.assertEqual(observe_scroll(a,b,{'direction':'up'}),'moved')
                    self.assertEqual(observe_scroll(b,a,{'direction':'down'}),'moved')
                    self.assertEqual(observe_scroll(a,b,{'direction':'down'}),'opposite')

    def test_overlap_direction_and_partial_movement(self):
        for delta in (20,140,280):
            self.assertEqual(observe_scroll(screen(500),screen(500-delta),{'direction':'down'}),'moved')
            self.assertEqual(observe_scroll(screen(500),screen(500+delta),{'direction':'up'}),'moved')
        self.assertEqual(observe_scroll(screen(500),screen(640),{'direction':'down'}),'opposite')

    def test_static_clock_noise_animation_and_rotation_are_not_progress(self):
        original=screen(500);clock=original.copy();ImageDraw.Draw(clock).rectangle((0,0,360,60),fill='black')
        self.assertEqual(observe_scroll(original,clock,{}),'stationary')
        noise=Image.fromarray(np.clip(np.asarray(original).astype(int)+2,0,255).astype('uint8'))
        self.assertEqual(observe_scroll(original,noise,{}),'stationary')
        changed=original.copy();ImageDraw.Draw(changed).rectangle((30,250,180,330),fill='red')
        self.assertEqual(observe_scroll(original,changed,{}),'changed')
        self.assertEqual(observe_scroll(original,original.rotate(90,expand=True),{}),'geometry-changed')
        self.assertEqual(observe_scroll(Image.new('RGB',(360,800),'white'),Image.new('RGB',(360,800),'black'),{}),'changed')


class BoundarySessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.engine=Engine(self.tmp.name,FakeAdb())
        self.capture=FakeCapture();self.engine.capture=self.capture;self.chat=ChatSessions(self.engine)
        self.key=self.chat.start({'serial':'TEST-01'})['id']
        self.wait(lambda r:r['state']=='recording' and len(r['pages'])==1)
        self.offset=280;self.calls=0;self.stuck=False;self.delayed=0;self.pending=None
        self.source=self.capture.sources[0]
        self.original_snapshot=self.source.video_frames.snapshot
        self.source.video_frames.snapshot=self.snapshot
        self.capture.swipe=self.swipe
    def tearDown(self):self.chat.shutdown();self.engine.shutdown();self.tmp.cleanup()
    def wait(self,predicate,timeout=30):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            row=self.chat.get(self.key)
            if predicate(row):return row
            time.sleep(.025)
        self.fail('timeout '+str(self.chat.get(self.key)))
    def snapshot(self,*args,**kwargs):
        if self.pending is not None:
            self.delayed-=1
            if self.delayed<=0:self.offset=self.pending;self.pending=None
        image=screen(self.offset);raw=io.BytesIO();image.save(raw,format='PNG')
        meta=self.original_snapshot(*args,**kwargs)[2]
        return raw.getvalue(),image,{**meta,'width':360,'height':800}
    def swipe(self,source,image,options,stop):
        self.calls+=1
        if self.stuck:return
        value=max(0,self.offset-140) if options['direction']=='down' else min(560,self.offset+140)
        if self.delayed:self.pending=value
        else:self.offset=value
    def auto(self,**kwargs):
        with self.chat.lock:
            self.chat.command(self.key,{'action':'auto','mode':'boundary','limit':20,**kwargs})
            self.chat.edit(self.key,lambda r:r['options'].update(interval=.03))
    def paused(self):return self.wait(lambda r:not r['auto'] and not r['turnBusy'])
    def test_unknown_length_reaches_both_boundaries_keeps_video_and_observation_evidence(self):
        for direction,word in [('down','顶部'),('up','底部')]:
            self.offset=280;self.calls=0;self.auto(direction=direction);row=self.paused()
            self.assertEqual(row['scrollStatus']['status'],'suspected-boundary')
            self.assertIn(word,row['scrollStatus']['reason']);self.assertEqual(self.calls,5)
            self.assertEqual(row['scrollStatus']['stationaryChecks'],3)
            self.assertEqual(row['state'],'recording');self.assertTrue(self.chat.active())
            refs=row['scrollStatus']['pages'];self.assertEqual(len(refs),3)
            self.assertTrue(all((self.chat.path(self.key)/row['pages'][n-1]['path']).is_file() for n in refs))
        self.chat.command(self.key,{'action':'stop'});self.chat.runs[self.key]['thread'].join(6)
        with zipfile.ZipFile(self.chat.export(self.key)) as z:
            self.assertIn('疑似到达底部',z.read('index.html').decode())
            manifest=json.loads(z.read('manifest.json'))
            self.assertEqual(manifest['session']['scrollStatus']['status'],'suspected-boundary')
            self.assertTrue(manifest['session']['segments'])
    def test_no_working_scroll_or_slow_load_is_not_reported_as_endpoint(self):
        self.stuck=True;self.auto();row=self.paused()
        self.assertEqual(row['scrollStatus']['status'],'indeterminate');self.assertEqual(self.calls,1)
        self.assertTrue(any(p['reason']=='boundary-check' for p in row['pages']))
    def test_delayed_load_is_rechecked_without_extra_gesture(self):
        self.delayed=3;self.auto(limit=1);row=self.paused()
        self.assertEqual(self.calls,1);self.assertEqual(row['scrollStatus']['progressTurns'],1)
        self.assertEqual(row['scrollStatus']['status'],'limit')
        self.assertTrue(any(p['reason']=='boundary-check' for p in row['pages']))
        self.assertFalse(any('疑似到达' in e['message'] for e in row['events']))

    def test_unmatched_transition_waits_then_recovers_without_extra_gesture(self):
        calls=0
        def snapshot(*args,**kwargs):
            nonlocal calls
            calls+=1
            raw,image,meta=self.snapshot(*args,**kwargs)
            # The first two post-gesture frames show a stable loading placeholder.
            if calls in (2,3):
                image=Image.new('RGB',image.size,'#8aaacc')
                encoded=io.BytesIO();image.save(encoded,format='PNG');raw=encoded.getvalue()
            return raw,image,meta
        self.source.video_frames.snapshot=snapshot
        self.auto(limit=1);row=self.paused()
        self.assertEqual(self.calls,1);self.assertEqual(row['scrollStatus']['progressTurns'],1)
        self.assertEqual(row['scrollStatus']['status'],'limit');self.assertEqual(row['state'],'recording')
        self.assertTrue(any('暂未确认内容位移' in e['message'] for e in row['events']))
        self.assertTrue(any(p['reason']=='boundary-check' for p in row['pages']))

    def test_unmatched_page_still_pauses_after_recheck_without_blind_retry(self):
        def snapshot(*args,**kwargs):
            raw,image,meta=self.snapshot(*args,**kwargs)
            if self.calls:
                image=Image.new('RGB',image.size,'#8aaacc')
                encoded=io.BytesIO();image.save(encoded,format='PNG');raw=encoded.getvalue()
            return raw,image,meta
        self.source.video_frames.snapshot=snapshot
        self.auto();row=self.paused()
        self.assertEqual(self.calls,1);self.assertEqual(row['scrollStatus']['status'],'indeterminate')
        self.assertEqual(row['state'],'recording');self.assertIn('等待复查后',row['scrollStatus']['reason'])
        self.assertTrue(any(p['reason']=='boundary-check' for p in row['pages']))
    def test_pause_during_boundary_wait_does_not_publish_false_endpoint(self):
        self.auto()
        self.wait(lambda r:(r.get('scrollStatus') or {}).get('status')=='checking')
        self.chat.command(self.key,{'action':'pause'});row=self.paused()
        calls=self.calls;time.sleep(.1)
        self.assertEqual(self.calls,calls);self.assertEqual(row['scrollStatus']['status'],'paused')
        self.assertEqual(row['state'],'recording')
    def test_failed_gesture_not_retried_and_limit_not_endpoint(self):
        with patch.object(self.capture,'swipe',side_effect=ValueError('control timeout')) as gesture:
            self.auto();row=self.paused();self.assertEqual(gesture.call_count,1)
        self.assertEqual(row['scrollStatus']['status'],'indeterminate');self.assertEqual(row['state'],'recording')
        self.auto(limit=1);row=self.paused()
        self.assertEqual(row['scrollStatus']['status'],'limit');self.assertEqual(self.calls,1)
        self.assertFalse(any('疑似到达' in e['message'] for e in row['events']))
    def test_validation_rejects_unknown_mode(self):
        with self.assertRaises(ValueError):self.chat.command(self.key,{'action':'auto','mode':'unlimited'})

    def test_new_movement_resets_consecutive_boundary_checks(self):
        self.offset=560
        def intermittent(source,image,options,stop):
            self.calls+=1
            if self.calls in (1,3):self.offset-=140
        self.capture.swipe=intermittent;self.auto();row=self.paused()
        self.assertEqual(self.calls,6);self.assertEqual(row['scrollStatus']['stationaryChecks'],3)
        self.assertEqual(row['scrollStatus']['progressTurns'],2)
        self.assertEqual(row['scrollStatus']['status'],'suspected-boundary')

    def test_wrong_direction_pauses_without_endpoint_claim(self):
        self.capture.swipe=lambda *args:setattr(self,'offset',self.offset+140)
        self.auto(direction='down');row=self.paused()
        self.assertEqual(row['scrollStatus']['status'],'indeterminate')
        self.assertIn('相反',row['scrollStatus']['reason']);self.assertEqual(row['state'],'recording')


if __name__=='__main__':unittest.main()
