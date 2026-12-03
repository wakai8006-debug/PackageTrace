"""Real loopback protocol tests; no contact with the user's ADB service/phone."""
import io
import os
from pathlib import Path
import socket
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'modules/mobile-forensics/engine'))
from adb_shared import SharedAdb, read_exact
from mobile import Adb


def string(value):
    raw = value.encode() if isinstance(value, str) else value
    return f'{len(raw):04x}'.encode() + raw


def frame(kind, data): return struct.pack('<BI', kind, len(data)) + data


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    def __init__(self):
        super().__init__(('127.0.0.1', 0), Handler)
        self.calls = []; self.files = {}; self.forwarded = set(); self.rows = 'PHONE\tdevice model:Test_Phone\n'
        self.closed_shells = threading.Event()
        self.thread = threading.Thread(target=self.serve_forever, kwargs={'poll_interval':.02}, daemon=True)
        self.thread.start()
    def close(self): self.shutdown(); self.server_close(); self.thread.join(1)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        sock = self.request; sock.settimeout(2)
        def req():
            value = read_exact(sock, int(read_exact(sock, 4), 16)).decode()
            self.server.calls.append(value)
            return value
        def sync(kind, data=b''): sock.sendall(struct.pack('<4sI', kind, len(data)) + data)
        try:
            service = req()
            if service == 'host:devices-l': sock.sendall(b'OKAY'+string(self.server.rows)); return
            if service == 'host:version': sock.sendall(b'OKAY00040027'); return
            if service.startswith('host-serial:PHONE:'):
                if ':forward:tcp:0;' in service:
                    self.server.forwarded.add(54123); sock.sendall(b'OKAYOKAY'+string('54123')); return
                if service.endswith('killforward:tcp:54123'):
                    self.server.forwarded.discard(54123); sock.sendall(b'OKAYOKAY'); return
            if service != 'host:transport:PHONE': sock.sendall(b'FAIL'+string('unexpected request')); return
            sock.sendall(b'OKAY'); service = req(); sock.sendall(b'OKAY')
            if service == 'exec:screencap -p': sock.sendall(b'\x89PNG\r\n\x1a\n\x00\xff\n'); return
            if service.startswith('shell,v2,raw:'):
                command = service.split(':',1)[1]
                if command == 'hold':
                    while sock.recv(1024): pass
                    self.server.closed_shells.set(); return
                if command == 'timeout': time.sleep(.4); return
                if command == 'truncated': sock.sendall(frame(1,b'partial')); return
                if command == 'oversize': sock.sendall(struct.pack('<BI',1,2*1024*1024)); return
                if command == 'fail': sock.sendall(frame(2,b'Permission denied')+frame(3,b'\x07')); return
                payload = frame(1,b'line 1\nline 2\n')+frame(2,b'diagnostic\n')+frame(3,b'\x00')
                for offset in range(0,len(payload),3): sock.sendall(payload[offset:offset+3])
                return
            if service == 'sync:':
                kind,size=struct.unpack('<4sI',read_exact(sock,8)); path=read_exact(sock,size).decode()
                if kind == b'SEND':
                    chunks=[]
                    while True:
                        kind,size=struct.unpack('<4sI',read_exact(sock,8))
                        if kind==b'DONE': break
                        assert kind==b'DATA' and size<=65536
                        chunks.append(read_exact(sock,size))
                    self.server.files[path.rsplit(',',1)[0]]=b''.join(chunks);sync(b'OKAY');return
                if path=='/truncated': sync(b'DATA',b'partial');return
                if path not in self.server.files: sync(b'FAIL',b'No such file');return
                data=self.server.files[path]
                for offset in range(0,len(data),65536): sync(b'DATA',data[offset:offset+65536])
                sync(b'DONE')
        except (OSError,ValueError): pass


class SharedAdbTests(unittest.TestCase):
    def setUp(self): self.server=Server(); self.client=SharedAdb(self.server.server_address[1])
    def tearDown(self): self.server.close()

    def test_discovery_reuses_old_service_without_spawning_a_client(self):
        adb=Adb('unused',prefer_existing=True);adb.shared=self.client
        with patch('mobile.subprocess.Popen',side_effect=AssertionError('no process')), patch('mobile.subprocess.run',side_effect=AssertionError('no CLI')):
            rows=adb.devices();self.assertEqual(rows[0]['connection'],'shared');self.assertEqual(rows[0]['model'],'Test Phone')
            self.assertEqual(adb.run('PHONE','shell','getprop'), 'line 1\nline 2\n')
            with self.assertRaises(ValueError):adb.command('PHONE','shell','getprop')
            adb.close()
        self.assertIn('host:devices-l',self.server.calls)
        self.assertFalse(any('kill' in c or 'start' in c for c in self.server.calls))
        self.assertIn('PHONE',self.client.devices())

    def test_private_fallback_only_when_existing_service_has_no_device(self):
        self.server.rows='';adb=Adb('fixture',prefer_existing=True);adb.shared=self.client
        result=subprocess.CompletedProcess([],0,b'List of devices attached\nPRIVATE device model:Own\n',b'')
        with patch.object(adb.server,'ensure',return_value=55444),patch('mobile.subprocess.run',return_value=result) as run:
            self.assertEqual(adb.devices()[0]['connection'],'private')
            self.assertIn('55444',run.call_args.args[0]);self.assertNotIn('5037',run.call_args.args[0])

    def test_device_disappears_without_sending_commands_to_another_server(self):
        adb=Adb('fixture',prefer_existing=True);adb.shared=self.client;adb.devices()
        self.server.rows=''
        result=subprocess.CompletedProcess([],0,b'List of devices attached\nPHONE device model:Moved\n',b'')
        with patch.object(adb.server,'ensure',return_value=55444),patch('mobile.subprocess.run',return_value=result):
            self.assertEqual(adb.devices(),[]);self.assertEqual(adb.routes['PHONE'],'shared')
            self.assertEqual(adb.devices(refresh_routes=True)[0]['connection'],'private')
            self.assertEqual(adb.routes['PHONE'],'private')

    def test_unauthorized_and_offline_devices_are_preserved(self):
        self.server.rows='LOCKED unauthorized\nOFF offline\n'
        adb=Adb('unused',prefer_existing=True);adb.shared=self.client
        self.assertEqual([r['state'] for r in adb.devices()],['unauthorized','offline'])
        with self.assertRaisesRegex(ValueError,'未授权'):adb.require('LOCKED')

    def test_shell_status_stderr_and_fragmented_frames(self):
        self.assertEqual(self.client.run('PHONE','shell','echo','hello'), 'line 1\nline 2\n')
        with self.assertRaisesRegex(ValueError,'Permission denied'):self.client.run('PHONE','shell','fail')
        with self.assertRaisesRegex(ValueError,'中断'):self.client.run('PHONE','shell','truncated')
        with self.assertRaisesRegex(ValueError,'过大'):self.client.run('PHONE','shell','oversize')

    def test_binary_exec_preserves_png_bytes(self):
        self.assertEqual(self.client.run('PHONE','exec-out','screencap','-p',binary=True),b'\x89PNG\r\n\x1a\n\x00\xff\n')

    def test_sync_roundtrip_unicode_paths_and_multiple_chunks(self):
        data=os.urandom(150003)
        with tempfile.TemporaryDirectory() as root:
            source=Path(root)/'原始 sample.bin';target=Path(root)/'结果.bin';source.write_bytes(data)
            self.client.run('PHONE','push',str(source),'/data/local/tmp/sample')
            self.client.run('PHONE','pull','/data/local/tmp/sample',str(target))
            self.assertEqual(target.read_bytes(),data)
            self.assertEqual(len(list(Path(root).iterdir())),2)

    def test_pull_failure_preserves_existing_target_and_cleans_partial(self):
        with tempfile.TemporaryDirectory() as root:
            target=Path(root)/'out';target.write_bytes(b'original')
            for remote in ('/missing','/truncated'):
                with self.assertRaises(ValueError):self.client.run('PHONE','pull',remote,str(target))
                self.assertEqual(target.read_bytes(),b'original');self.assertEqual(list(Path(root).iterdir()),[target])

    def test_forward_create_and_remove_only_owned_port(self):
        port=self.client.run('PHONE','forward','tcp:0','localabstract:own')
        self.assertEqual(port,'54123');self.assertEqual(self.server.forwarded,{54123})
        self.client.run('PHONE','forward','--remove','tcp:'+port)
        self.assertEqual(self.server.forwarded,set())
        self.assertFalse(any('killforward-all' in c for c in self.server.calls))

    def test_streaming_process_has_stdout_and_real_exit_status(self):
        proc=self.client.spawn('PHONE','shell','echo',stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        self.assertEqual(proc.stdout.read(),b'line 1\nline 2\ndiagnostic\n');self.assertEqual(proc.wait(2),0);proc.stdout.close()
        proc=self.client.spawn('PHONE','shell','fail',stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        self.assertEqual(proc.wait(2),7);self.assertEqual(proc.stderr.read(),b'Permission denied');proc.stderr.close()

    def test_stream_termination_does_not_stop_shared_service(self):
        proc=self.client.spawn('PHONE','shell','hold')
        try:
            self.assertIsNone(proc.poll())
            with self.assertRaises(subprocess.TimeoutExpired):proc.wait(.02)
            proc.terminate();proc.wait(2)
            self.assertTrue(self.server.closed_shells.wait(1));self.assertIn('PHONE',self.client.devices())
        finally:
            if proc.stderr:proc.stderr.close()

    def test_deadline_terminates_unresponsive_operation(self):
        before=time.monotonic()
        with self.assertRaisesRegex(ValueError,'超时'):self.client.run('PHONE','shell','timeout',timeout=.08)
        self.assertLess(time.monotonic()-before,.35)

    def test_no_implicit_default_device_or_server_mutation(self):
        with self.assertRaisesRegex(ValueError,'不支持'):self.client.run('PHONE','kill-server')
        adb=Adb('unused',prefer_existing=True);adb.shared=self.client;adb.devices()
        with self.assertRaisesRegex(ValueError,'序列号'):adb.run('bad;serial','shell','echo')
        self.assertFalse(any('transport-any' in c or 'kill' in c for c in self.server.calls))


if __name__=='__main__':unittest.main()
