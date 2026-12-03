"""Owned foreground ADB lifecycle, shared design with PackageTrace mobile-forensics.

This class never connects to or stops the global 5037 server. The connection
broker may separately reuse it through the version-neutral ADB socket protocol.
"""
from collections import deque
import os
import socket
import subprocess
import threading
import time

CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0


def child_environment():
    env = dict(os.environ)
    for name in ('ADB_SERVER_SOCKET', 'ANDROID_ADB_SERVER_ADDRESS', 'ANDROID_ADB_SERVER_PORT', 'ANDROID_SERIAL'):
        env.pop(name, None)
    env['ADB_MDNS_AUTO_CONNECT'] = '0'
    return env


class LocalAdbServer:
    def __init__(self, binary):
        self.binary = binary
        self.process = None
        self.port = None
        self.lock = threading.RLock()
        self.closed = False
        self.logs = deque(maxlen=8)

    @staticmethod
    def _ready(port):
        def read(sock, n):
            result = b''
            while len(result) < n:
                part = sock.recv(n - len(result))
                if not part: raise OSError('Incomplete ADB handshake')
                result += part
            return result
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=.2) as sock:
                sock.sendall(b'000chost:version')
                if read(sock, 4) != b'OKAY': return False
                size = int(read(sock, 4), 16)
                return 0 < size <= 8 and int(read(sock, size), 16) > 0
        except (OSError, ValueError): return False

    def _drain(self, process):
        try:
            for line in iter(lambda: process.stderr.readline(2048), b''):
                self.logs.append(line.decode('utf-8', errors='replace').strip())
        except (OSError, ValueError): pass

    def ensure(self):
        with self.lock:
            if self.closed: raise ValueError('网络模块正在关闭')
            if self.process and self.process.poll() is None: return self.port
            self._stop()
            if not self.binary: raise ValueError('内置 ADB 不完整，请恢复网络模块 tools 目录')
            # A foreground server must successfully bind before any client is run.
            while self.port in (None, 5037):
                with socket.socket() as reservation:
                    reservation.bind(('127.0.0.1', 0))
                    self.port = reservation.getsockname()[1]
            self.logs.clear()
            try:
                self.process = subprocess.Popen(
                    [self.binary, '-L', f'tcp:{self.port}', 'server', 'nodaemon'],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    env=child_environment(), creationflags=CREATE_NO_WINDOW)
                threading.Thread(target=self._drain, args=(self.process,), daemon=True).start()
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    if self.process.poll() is not None:
                        raise ValueError('内置 ADB 服务启动失败，请检查网络模块 tools 目录是否完整')
                    if self._ready(self.port) and self.process.poll() is None: return self.port
                    time.sleep(.05)
                raise ValueError('独立 ADB 服务启动超时，请重试或检查 ADB 依赖文件')
            except OSError as exc:
                self._stop()
                raise ValueError('无法启动独立 ADB 服务，请检查 ADB 路径及依赖文件') from exc
            except Exception:
                self._stop()
                raise

    def _stop(self):
        process, self.process = self.process, None
        self.port = None
        if process:
            try:
                if process.poll() is None:
                    process.terminate()
                    try: process.wait(timeout=2)
                    except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=1)
            finally:
                if process.stderr: process.stderr.close()

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()
