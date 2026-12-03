import asyncio
import io
from pathlib import Path
import socket
import subprocess
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules/mobile-forensics/engine'))
from mobile import Engine
from mirror import Session, Mirror, control_packet


class AdbFixture:
    binary = 'fixture-adb'
    def spawn(self, serial, *args, **kwargs): return subprocess.Popen([self.binary, '-s', serial, *args], **kwargs)
    def __init__(self, port=1): self.calls = []; self.port = port
    def require(self, serial):
        if serial != 'FIXTURE': raise ValueError('设备未授权')
        return {'serial': serial, 'state': 'device'}
    def run(self, serial, *args, **kwargs):
        self.require(serial); self.calls.append(args)
        return str(self.port) if args[:2] == ('forward', 'tcp:0') else ''


class ProcessFixture:
    def __init__(self, *args, **kwargs): self.stdout = io.BytesIO(); self.exited = False
    def poll(self): return None if not self.exited else 0
    def wait(self, **kwargs): self.exited = True; return 0
    def terminate(self): self.exited = True
    def kill(self): self.exited = True


class MirrorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.adb = AdbFixture(); self.engine = Engine(self.temp.name, self.adb)
        self.mirror = Mirror(self.engine, Path(__file__).resolve().parent.parent / 'modules/mobile-forensics/tools')
    def tearDown(self):
        if self.mirror.session and self.mirror.session.thread.ident: self.mirror.shutdown()
        self.engine.shutdown(); self.temp.cleanup()
    def session(self):
        item = Session(self.adb, Path('server'), 'FIXTURE', 1280, False, lambda *args: None)
        self.mirror.session = item
        return item
    def test_touch_matches_wire_protocol_and_rotation_coordinates(self):
        data = control_packet({'type': 'touch', 'action': 0, 'x': 123, 'y': 234, 'width': 720, 'height': 1280})
        self.assertEqual(len(data), 32)
        self.assertEqual(struct.unpack('>BBQiiHHHII', data), (2, 0, (1 << 64) - 2, 123, 234, 720, 1280, 65535, 1, 1))
        data = control_packet({'type': 'scroll', 'x': 1, 'y': 2, 'width': 720, 'height': 1280, 'vertical': -1.5})
        self.assertEqual(struct.unpack('>BiiHHhhI', data), (3, 1, 2, 720, 1280, 0, -3072, 0))
    def test_unicode_paste_and_paired_keys(self):
        data = control_packet({'type': 'text', 'text': '中文 A'})
        self.assertEqual(data[0], 9); self.assertEqual(data[9], 1)
        self.assertEqual(struct.unpack('>I', data[10:14])[0], len('中文 A'.encode()))
        self.assertEqual(data[14:].decode(), '中文 A')
        data = control_packet({'type': 'key', 'key': 'home'})
        self.assertEqual(data[:14], struct.pack('>BBIII', 0, 0, 3, 0, 0))
        self.assertEqual(data[14:], struct.pack('>BBIII', 0, 1, 3, 0, 0))
        self.assertEqual(control_packet({'type':'displayPower','on':False}),b'\x0a\x00')
        self.assertEqual(control_packet({'type':'displayPower','on':True}),b'\x0a\x01')
        with self.assertRaises(ValueError):control_packet({'type':'displayPower','on':'false'})
    def test_control_rejects_arbitrary_commands_and_invalid_numbers(self):
        for event in ({'type': 'shell', 'command': 'id'}, {'type': 'key', 'key': 'unknown'}, {'type': 'text', 'text': 'a'*4097},
                      {'type': 'touch', 'action': 0, 'x': -1, 'y': 0, 'width': 100, 'height': 100},
                      {'type': 'scroll', 'x': 0, 'y': 0, 'width': 100, 'height': 100, 'vertical': float('nan')},
                      {'type': 'touch', 'action': True, 'x': 0, 'y': 0, 'width': 100, 'height': 100}):
            with self.assertRaises(ValueError): control_packet(event)
    def test_readonly_auto_scroll_and_stale_sessions_block_control(self):
        item = self.session(); item.read_only = True
        with self.assertRaisesRegex(ValueError, '只读'): self.mirror.control(item.id, {'type': 'key', 'key': 'home'})
        self.mirror.mode(item.id, False)
        with patch.object(self.engine, 'jobs', return_value=[{'serial': 'FIXTURE', 'kind': 'longshot', 'status': 'running'}]):
            with self.assertRaisesRegex(ValueError, '自动滚屏'): self.mirror.control(item.id, {'type': 'key', 'key': 'home'})
        with self.assertRaises(ValueError): self.mirror.control('old-session', {'type': 'release'})
        with self.assertRaises(ValueError): self.mirror.stop('old-session')
    def test_single_player_and_settings_guard(self):
        item = self.session(); item.claim()
        with self.assertRaises(ValueError): item.claim()
        with self.assertRaisesRegex(ValueError, '断开'): self.mirror.save_settings('')
        with self.assertRaisesRegex(ValueError, '断开'): self.mirror.start({'serial': 'FIXTURE'})
    def test_server_integrity_and_authorized_device(self):
        with self.assertRaisesRegex(ValueError, '未授权'): self.mirror.start({'serial': 'OTHER'})
        with self.assertRaises(ValueError): self.mirror.start({'serial': 'FIXTURE', 'quality': 1000})
        self.mirror.tools = Path(self.temp.name)
        (self.mirror.tools / 'scrcpy-server').write_bytes(b'not a server')
        with self.assertRaisesRegex(ValueError, '校验'): self.mirror.start({'serial': 'FIXTURE'})
        self.assertEqual(self.adb.calls, [])
    def test_release_touch_and_stale_dimensions(self):
        item = self.session(); item.state = 'live'; item.width = 720; item.height = 1280
        class Sink:
            def __init__(self): self.data = []
            def sendall(self, data): self.data.append(data)
        sink = Sink(); item.control = sink
        event = {'type': 'touch', 'action': 0, 'x': 2, 'y': 3, 'width': 720, 'height': 1280}
        item.send(event); item.release_touch(); self.assertEqual(sink.data[-1][1], 3)
        with self.assertRaisesRegex(ValueError, '方向'): item.send({**event, 'width': 1280, 'height': 720})
        self.assertEqual(len(sink.data), 2)
    def test_fragmented_video_handshake_orientation_and_owned_cleanup(self):
        listener = socket.socket(); listener.bind(('127.0.0.1', 0)); listener.listen(2); listener.settimeout(4)
        self.adb.port = listener.getsockname()[1]; item = self.session(); item.claim(); received = []
        def device():
            with listener:
                video, _ = listener.accept()
                with video:
                    video.sendall(b'\0'); control, _ = listener.accept()
                    with control:
                        payload = b'Fixture'.ljust(64, b'\0') + b'h264' + struct.pack('>III', 0x80000000, 720, 1280)
                        payload += struct.pack('>QI', 1 << 62, 4) + b'conf'
                        payload += struct.pack('>QI', (1 << 61) | 42, 3) + b'key'
                        payload += struct.pack('>III', 0x80000000, 1280, 720)
                        for i in range(0, len(payload), 3): video.sendall(payload[i:i+3])
                        control.settimeout(4); received.append(control.recv(128))
                        item.stop_event.wait(4)
        thread = threading.Thread(target=device); thread.start()
        with patch('mirror.subprocess.Popen', ProcessFixture):
            item.thread.start()
            packets = [item.packets.get(timeout=4) for _ in range(5)]
            self.assertEqual(packets[0], b'h264'); self.assertEqual((item.width, item.height), (1280, 720))
            self.assertEqual(packets[3], struct.pack('>QI', (1 << 61) | 42, 3) + b'key')
            item.send({'type': 'key', 'key': 'home'}); item.stop(); item.thread.join(5); thread.join(5)
        self.assertTrue(item.cleaned.is_set()); self.assertFalse(item.thread.is_alive())
        self.assertEqual(received, [control_packet({'type': 'key', 'key': 'home'})])
        self.assertIn(('forward', '--remove', f'tcp:{self.adb.port}'), self.adb.calls)
        removed = [c for c in self.adb.calls if c[:3] == ('shell', 'rm', '-f')]
        self.assertEqual(removed, [('shell', 'rm', '-f', item.remote)])
    def test_stream_disconnect_stops_session(self):
        item = self.session(); item.claim(); item.packets.put(b'h264')
        async def consume():
            stream = item.stream(); self.assertEqual(await anext(stream), b'h264'); await stream.aclose()
        asyncio.run(consume()); self.assertTrue(item.stop_event.is_set())
    def test_recording_outlives_preview_and_can_attach_again(self):
        item=self.session();item.capture_users=1;item.claim();item.packets.put(b'h264')
        async def consume():
            stream=item.stream();await anext(stream);await stream.aclose()
        asyncio.run(consume())
        self.assertFalse(item.stop_event.is_set());self.assertFalse(item.claimed)
        self.mirror.stop(item.id);self.assertFalse(item.stop_event.is_set())
        item.claim();self.assertTrue(item.claimed)
        item.stop()
    def test_preview_queue_overflow_does_not_interrupt_capture(self):
        item=self.session();item.capture_users=1;item.claim()
        for _ in range(128):item.packets.put(b'frame')
        item._offer(struct.pack('>QI',42,3)+b'key')
        self.assertFalse(item.stop_event.is_set());self.assertTrue(item.preview_wait_key)
    def test_audit_never_records_input_text(self):
        item = self.session(); self.mirror.audit('connected', item)
        text = (self.engine.root / 'device-actions.jsonl').read_text()
        self.assertIn('mirror.connected', text); self.assertNotIn('clipboard', text)

if __name__ == '__main__': unittest.main()
