from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import av

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'modules/mobile-forensics/engine'))
from video_capture import VideoFrames, Mp4Recorder, PacketBuffer
from video_fixture import packets


class VideoCaptureTests(unittest.TestCase):
    def test_snapshot_decodes_latest_stream_frame_at_stream_dimensions(self):
        frames=VideoFrames()
        for packet in packets():frames.feed(packet)
        raw,image,meta=frames.snapshot(threading.Event())
        self.assertTrue(raw.startswith(b'\x89PNG'));self.assertEqual(image.size,(96,160))
        self.assertEqual(meta['source'],'scrcpy-video');self.assertAlmostEqual(meta['framePtsUs'],733333,delta=1)
        r,g,b=image.getpixel((20,20));self.assertAlmostEqual(r,53,delta=6)
        frames.close()
        with self.assertRaisesRegex(ValueError,'旧画面'):frames.snapshot(threading.Event())

    def test_fragmented_mp4_roundtrip_without_transcoding(self):
        with tempfile.TemporaryDirectory() as root:
            saved=[];writer=Mp4Recorder(root,lambda *r:saved.append(r))
            for packet in packets():writer.feed(packet)
            writer.close();self.assertEqual(len(saved),1)
            path,meta=saved[0]
            self.assertTrue(meta['losslessRemux']);self.assertFalse(meta['incomplete'])
            self.assertIn(b'moof',path.read_bytes())
            with av.open(str(path)) as source:
                decoded=list(source.decode(video=0));self.assertEqual(len(decoded),12)
                self.assertEqual((decoded[0].width,decoded[0].height),(96,160))
                self.assertAlmostEqual(float(decoded[-1].pts*decoded[-1].time_base),.733333,places=5)

    def test_rotation_and_reconnect_produce_separate_playable_parts(self):
        with tempfile.TemporaryDirectory() as root:
            saved=[];writer=Mp4Recorder(root,lambda *r:saved.append(r))
            for dimensions in ((96,160),(160,96),(96,160)):
                for packet in packets(*dimensions):writer.feed(packet)
            writer.close()
            self.assertEqual(len(saved),3)
            for (path,_),size in zip(saved,[(96,160),(160,96),(96,160)]):
                with av.open(str(path)) as source:
                    decoded=list(source.decode(video=0));self.assertEqual((decoded[0].width,decoded[0].height),size)

    def test_slow_preview_does_not_close_recording_subscription(self):
        frames=VideoFrames();first=frames.subscribe();second=frames.subscribe()
        for packet in packets():frames.feed(packet)
        frames.unsubscribe(first)
        self.assertFalse(second.closed)
        frames.close();received=[]
        while (packet:=second.get()) is not None:received.append(packet)
        self.assertGreater(len(received),12)

    def test_buffer_overflow_is_explicit_and_existing_packets_remain(self):
        buffer=PacketBuffer()
        with patch('video_capture.BUFFER_LIMIT',6):buffer.put(b'first');buffer.put(b'too much')
        self.assertEqual(buffer.get(),b'first')
        with self.assertRaisesRegex(ValueError,'写入'):buffer.get()

    def test_cancel_or_timeout_while_waiting_for_initial_frame(self):
        stop=threading.Event();stop.set()
        with self.assertRaises(InterruptedError):VideoFrames().snapshot(stop)
        with self.assertRaisesRegex(ValueError,'超时'):VideoFrames().snapshot(threading.Event(),timeout=.01)

    def test_disk_full_preserves_previously_received_frames(self):
        with tempfile.TemporaryDirectory() as root:
            saved=[];writer=Mp4Recorder(root,lambda *r:saved.append(r));rows=packets()
            for packet in rows[:4]:writer.feed(packet)
            writer.disk_checked=0
            with patch('video_capture.shutil.disk_usage',return_value=type('Usage',(),{'free':0})()):
                with self.assertRaisesRegex(ValueError,'空间'):writer.feed(rows[4])
            writer.close();self.assertEqual(len(saved),1)
            with av.open(str(saved[0][0])) as source:self.assertEqual(len(list(source.decode(video=0))),2)

    def test_restart_registers_unfinished_mp4_as_incomplete_evidence(self):
        from mobile import Engine, atomic_json
        with tempfile.TemporaryDirectory() as root:
            job='a'*32;folder=Path(root)/'jobs'/job;(folder/'originals').mkdir(parents=True)
            writer=Mp4Recorder(folder/'originals',lambda *args:None)
            for packet in packets():writer.feed(packet)
            writer.close()
            atomic_json(folder/'job.json',{'id':job,'status':'running','kind':'record','createdAt':'test','artifacts':[]})
            engine=Engine(root)
            try:
                saved=engine.job(job);self.assertEqual(saved['status'],'interrupted')
                self.assertTrue(saved['artifacts'][0]['incomplete']);self.assertTrue(saved['artifacts'][0]['recovered'])
                self.assertTrue((folder/'manifest.json').is_file())
            finally:engine.adb.close()


if __name__=='__main__':unittest.main()
