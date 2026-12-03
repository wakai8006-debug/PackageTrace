"""Cross-platform source isolation, identity claims and actual H.264 output."""
from pathlib import Path
import copy
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'modules/mobile-forensics/engine'))
from mobile import Engine
from device_sources import DeviceSources, WINDOW_CAPS
from window_source import WindowEncoder, crop_rect
from video_capture import VideoFrames, Mp4Recorder
import av
import numpy as np

class Adb:
    binary='test'
    def devices(self,**kw): return [{'serial':'ADB','state':'device','model':'ADB compatible Harmony'}]
    def require(self,serial):
        if serial!='ADB': raise ValueError('No Android device')
        return self.devices()[0]

class DeviceSourcesTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.engine=Engine(Path(self.temp.name),Adb());self.sources=self.engine.sources
        self.window={'hwnd':100,'pid':50,'processStarted':12345,'class':'owned-test','title':'test','minimized':False}
        self.sources.windows={'window-token':self.window}
    def tearDown(self): self.engine.shutdown();self.temp.cleanup()
    def register(self,platform='ios',**changes):
        with patch('device_sources.capture_preview',return_value=(b'png',(320,640))),patch('device_sources.same_window'):
            receipt=self.sources.preview('window-token')['receipt']
            return self.sources.register(dict(receipt=receipt,platform=platform,model='Synthetic phone',osVersion='test',
                deviceIdentifier='operator-id',mirrorSoftware='fixture',confirmedFullScreen=True,
                crop={'x':0,'y':0,'width':320,'height':640},**changes))
    def test_ios_and_next_are_manual_window_sources_not_claimed_usb(self):
        for platform in ('ios','harmony-next','harmony-adb'):
            row=self.register(platform)
            self.assertEqual(row['capabilities'],WINDOW_CAPS)
            self.assertEqual(row['provenance']['identitySource'],'operator')
            self.assertEqual(row['provenance']['platform'],platform)
            self.assertTrue(row['provenance']['computerEncoded'])
            with patch('device_sources.same_window'):
                for capability in ('autoScroll','control','apps','displayPower'):
                    with self.assertRaises(ValueError): self.sources.capability(row['serial'],capability)
                self.sources.capability(row['serial'],'record')
    def test_source_identity_is_pinned_and_results_are_copies(self):
        row=self.register();row['window']['pid']=999
        with patch('device_sources.same_window') as verify:
            result=self.sources.require(row['serial']);self.assertEqual(result['window']['pid'],50)
            self.assertEqual(verify.call_args.args[0]['processStarted'],12345)
        with patch('device_sources.same_window',side_effect=ValueError('closed')):
            with self.assertRaises(ValueError): self.sources.require(row['serial'])
            self.assertEqual(self.sources.enumerate()[-1]['state'],'offline')
    def test_android_failure_does_not_hide_window_source(self):
        row=self.register()
        with patch.object(self.engine.adb,'devices',side_effect=ValueError('adb failed')),patch('device_sources.same_window'):
            self.assertEqual(self.sources.enumerate()[0]['serial'],row['serial'])
    def test_configuration_rejected_while_capture_is_active(self):
        with patch('device_sources.capture_preview',return_value=(b'png',(320,640))):receipt=self.sources.preview('window-token')['receipt']
        worker=threading.Thread(target=lambda:None);worker.is_alive=lambda:True
        self.engine.threads['test']=worker
        try:
            with self.assertRaisesRegex(ValueError,'结束'):self.sources.register({'receipt':receipt})
        finally:self.engine.threads.clear()
    def test_crop_never_silently_trims_or_expands(self):
        for value in ({'x':0,'y':0,'width':319,'height':640},{'x':-1,'y':0,'width':320,'height':640},
                      {'x':2,'y':0,'width':320,'height':640},{'x':True,'y':0,'width':320,'height':640}):
            with self.assertRaises(ValueError):crop_rect(value,320,640)
        self.assertEqual(crop_rect({'x':2,'y':4,'width':100,'height':200},320,640),(2,4,100,200))
    def test_real_encoder_preserves_ratio_pts_and_honest_source(self):
        output=Path(self.temp.name)/'video';output.mkdir();saved=[]
        writer=Mp4Recorder(output,lambda path,meta:saved.append((path,meta)))
        writer.provenance={'source':'windows-mirror','identitySource':'operator','computerEncoded':True}
        frames=VideoFrames();frames.source='windows-mirror-frame';frames.provenance=writer.provenance
        def offer(raw):
            frames.feed(raw)
            if raw!=b'h264':writer.feed(raw)
        encoder=WindowEncoder(120,240,offer)
        for index in range(8):
            pixels=np.zeros((240,120,4),dtype=np.uint8);pixels[:]=[30,100+index,180,255]
            encoder.feed(pixels,1000000000+index*1000000)
        raw,image,meta=frames.snapshot(threading.Event());self.assertEqual(image.size,(120,240))
        self.assertEqual(meta['source'],'windows-mirror-frame');self.assertEqual(meta['framePtsUs'],700000)
        writer.close();self.assertEqual(len(saved),1)
        path,meta=saved[0];self.assertFalse(meta['losslessRemux']);self.assertEqual(meta['source'],'windows-mirror')
        with av.open(str(path)) as movie:
            decoded=list(movie.decode(video=0));self.assertEqual(len(decoded),8);self.assertEqual((decoded[0].width,decoded[0].height),(120,240))
    def test_stale_window_frame_is_not_saved_or_extended_to_disconnect_time(self):
        frames=VideoFrames();frames.provenance={'source':'windows-mirror'}
        packets=[];encoder=WindowEncoder(64,96,packets.append)
        encoder.feed(np.full((96,64,4),120,dtype=np.uint8),100000)
        for packet in packets:frames.feed(packet)
        frames.last_frame_received=time.monotonic()-3
        with self.assertRaisesRegex(ValueError,'旧画面'):frames.snapshot(threading.Event())
        output=Path(self.temp.name)/'stale';output.mkdir();saved=[]
        writer=Mp4Recorder(output,lambda path,meta:saved.append(path));writer.provenance={'source':'windows-mirror'}
        for packet in packets:
            if packet!=b'h264':writer.feed(packet)
        writer.last_received=time.monotonic()-30;writer.close()
        with av.open(str(saved[0])) as movie:self.assertLess(float(movie.streams.video[0].duration*movie.streams.video[0].time_base),.3)

if __name__=='__main__': unittest.main()
