import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'modules/mobile-forensics/engine'))
from adb_runtime import LocalAdbServer, child_environment
from mobile import Adb, Engine


class OwnedProcess:
    """TCP ADB version handshake, never binds the user's global ADB port."""
    def __init__(self, command, **kwargs):
        self.command = command; self.kwargs = kwargs; self.stderr = io.BytesIO()
        self.returncode = None; self.terminated = False
        self.sock = socket.socket(); self.sock.bind(('127.0.0.1', int(command[2].split(':')[-1])))
        self.sock.listen(); self.sock.settimeout(.05)
        def serve():
            while self.returncode is None:
                try:
                    client, _ = self.sock.accept()
                    with client:
                        client.settimeout(.2)
                        if client.recv(64) == b'000chost:version': client.sendall(b'OKAY00040029')
                except OSError: pass
        self.thread = threading.Thread(target=serve, daemon=True); self.thread.start()
    def poll(self): return self.returncode
    def terminate(self): self.terminated = True; self.returncode = 0; self.sock.close()
    def kill(self): self.terminate()
    def wait(self, **kwargs): self.thread.join(1); return self.returncode


class AdbIsolationTests(unittest.TestCase):
    def test_owned_server_binds_new_port_and_closes_without_global_kill(self):
        server = LocalAdbServer('fixture-adb'); created = []
        def spawn(*args, **kwargs):
            process = OwnedProcess(*args, **kwargs); created.append(process); return process
        with patch('adb_runtime.subprocess.Popen', side_effect=spawn):
            try:
                port = server.ensure()
                self.assertNotEqual(port, 5037)
                self.assertEqual(created[0].command, ['fixture-adb', '-L', f'tcp:{port}', 'server', 'nodaemon'])
                self.assertEqual(server.ensure(), port); self.assertEqual(len(created), 1)
            finally: server.close()
        self.assertTrue(created[0].terminated)
        self.assertIsNone(server.process)
        with self.assertRaisesRegex(ValueError, '关闭'): server.ensure()

    def test_concurrent_requests_start_only_one_owned_server(self):
        server = LocalAdbServer('fixture-adb')
        with patch('adb_runtime.subprocess.Popen', side_effect=OwnedProcess) as spawn:
            try:
                with ThreadPoolExecutor(max_workers=5) as pool:
                    ports = list(pool.map(lambda _: server.ensure(), range(5)))
                self.assertEqual(len(set(ports)), 1); self.assertEqual(spawn.call_count, 1)
            finally: server.close()

    def test_environment_cannot_redirect_clients_to_another_adb(self):
        keys = {'ADB_SERVER_SOCKET':'tcp:bad.invalid:5037', 'ANDROID_ADB_SERVER_ADDRESS':'bad.invalid',
                'ANDROID_ADB_SERVER_PORT':'5037', 'ANDROID_SERIAL':'UNSELECTED'}
        with patch.dict(os.environ, keys):
            env = child_environment()
            self.assertFalse(any(k in env for k in keys))
            self.assertEqual(env['ADB_MDNS_AUTO_CONNECT'], '0')
            self.assertEqual(os.environ['ANDROID_ADB_SERVER_PORT'], '5037')

    def test_queries_and_streaming_commands_use_identical_private_endpoint(self):
        adb = Adb('fixture-adb')
        with patch.object(adb.server, 'ensure', return_value=55117):
            with patch('mobile.subprocess.run', return_value=subprocess.CompletedProcess([],0,b'List of devices attached\n',b'')) as run:
                self.assertEqual(adb.devices(), [])
                self.assertEqual(run.call_args.args[0], ['fixture-adb','-H','127.0.0.1','-P','55117','devices','-l'])
            for command in (['shell','screenrecord','/sdcard/owned.mp4'], ['shell','app_process','/','server']):
                with patch('mobile.subprocess.Popen') as spawn:
                    adb.spawn('SELECTED', *command, stdout=subprocess.PIPE)
                    self.assertEqual(spawn.call_args.args[0], ['fixture-adb','-H','127.0.0.1','-P','55117','-s','SELECTED',*command])
                    self.assertEqual(spawn.call_args.kwargs['stdin'], subprocess.DEVNULL)
            with self.assertRaises(ValueError): adb.command('bad;serial', 'shell')

    def test_failed_server_does_not_run_a_default_port_client(self):
        class Failed:
            stderr = io.BytesIO(b'bind failed')
            def poll(self): return 1
        server = LocalAdbServer('fixture-adb')
        with patch('adb_runtime.subprocess.Popen', return_value=Failed()) as spawn:
            with self.assertRaisesRegex(ValueError, '独立 ADB 服务启动失败'): server.ensure()
        self.assertEqual(spawn.call_count, 1); self.assertIsNone(server.process)

    def test_adb_setting_change_closes_only_previous_owned_server(self):
        with tempfile.TemporaryDirectory() as root:
            engine = Engine(root); old = engine.adb
            with patch.object(old, 'close') as close:
                engine.save_settings('')
                close.assert_called_once()
                self.assertIsNot(engine.adb, old)
            engine.adb.close()

    def test_client_conflict_is_translated_to_recovery_instructions(self):
        adb = Adb('fixture-adb')
        failure = subprocess.CompletedProcess([],1,b'',b"adb server version (39) doesn't match this client (41)")
        with patch.object(adb.server, 'ensure', return_value=55117), patch('mobile.subprocess.run', return_value=failure):
            with self.assertRaisesRegex(ValueError, '独立 ADB 连接失败'): adb.devices()


if __name__ == '__main__': unittest.main()
