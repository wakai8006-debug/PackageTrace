"""Use an existing loopback ADB service without launching/upgrading/killing it.

Only the operations used by this module are implemented. Shell v2 requires
Android 7+; SYNC v1 and smart sockets work with both ADB server 39 and 41.
Protocol references: AOSP docs/dev/{services,sync}.md and shell_protocol.h.
"""
from contextlib import contextmanager
import io
import os
from pathlib import Path
import socket
import struct
import subprocess
import threading
import time
import uuid


def read_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk: raise ValueError('ADB 连接已中断，请刷新设备后重试')
        data.extend(chunk)
    return bytes(data)


def read_string(sock):
    size = int(read_exact(sock, 4), 16)
    return read_exact(sock, size)


def check_status(sock):
    status = read_exact(sock, 4)
    if status == b'FAIL': raise ValueError(read_string(sock).decode('utf-8', 'replace')[:600])
    if status != b'OKAY': raise ValueError('ADB 服务返回了无效响应')


def request(sock, service):
    raw = service.encode('utf-8')
    if len(raw) > 65535: raise ValueError('ADB 请求过长')
    sock.sendall(f'{len(raw):04x}'.encode() + raw)
    check_status(sock)


def shell_command(args):
    # Match adb shell: callers supply either one complete shell script or an
    # argument sequence (including CLASSPATH=... for scrcpy's app_process).
    return ' '.join(args)


def shell_frames(sock):
    while True:
        kind, size = struct.unpack('<BI', read_exact(sock, 5))
        if size > 1024 * 1024: raise ValueError('ADB shell 数据帧过大')
        data = read_exact(sock, size)
        if kind not in (1, 2, 3): raise ValueError('ADB shell 数据帧无效')
        if kind == 3 and size != 1: raise ValueError('ADB shell 退出状态无效')
        yield kind, data
        if kind == 3: return


class ShellProcess:
    """Small Popen-compatible handle; termination closes only this shell socket."""
    def __init__(self, sock, stdout, stderr):
        self.sock = sock
        self.returncode = None
        self.done = threading.Event()
        self.stdout = None
        self.stderr = io.BytesIO() if stderr == subprocess.PIPE else None
        self._writer = None
        self._merge = stderr == subprocess.STDOUT
        if stdout == subprocess.PIPE:
            reader, writer = os.pipe()
            self.stdout = os.fdopen(reader, 'rb')
            self._writer = os.fdopen(writer, 'wb', buffering=0)
        self.thread = threading.Thread(target=self._drain, daemon=True)
        self.thread.start()

    def _drain(self):
        code = 1
        try:
            for kind, data in shell_frames(self.sock):
                if kind == 3: code = data[0]; break
                if kind == 1 or self._merge:
                    if self._writer: self._writer.write(data)
                elif self.stderr and self.stderr.tell() < 65536:
                    self.stderr.write(data[:65536 - self.stderr.tell()])
        except (OSError, ValueError) as exc:
            if self.stderr and not self.stderr.closed:
                self.stderr.write(str(exc).encode('utf-8')[:600])
        finally:
            self.sock.close()
            if self._writer: self._writer.close()
            if self.stderr and not self.stderr.closed: self.stderr.seek(0)
            self.returncode = code
            self.done.set()

    def poll(self): return self.returncode

    def wait(self, timeout=None):
        if not self.done.wait(timeout): raise subprocess.TimeoutExpired('ADB shared shell', timeout)
        return self.returncode

    def terminate(self):
        try: self.sock.shutdown(socket.SHUT_RDWR)
        except OSError: pass
        self.sock.close()

    kill = terminate


class SharedAdb:
    def __init__(self, port=5037): self.port = port

    def connect(self, serial=None, service=None, timeout=25):
        sock = socket.create_connection(('127.0.0.1', self.port), timeout)
        try:
            if serial: request(sock, 'host:transport:' + serial)
            if service: request(sock, service)
            return sock
        except Exception:
            sock.close()
            raise

    @contextmanager
    def operation(self, serial=None, service=None, timeout=25):
        sock = None
        expired = threading.Event()
        def expire():
            expired.set()
            if sock:
                try: sock.shutdown(socket.SHUT_RDWR)
                except OSError: pass
        timer = threading.Timer(timeout, expire)
        timer.daemon = True
        timer.start()
        try:
            sock = self.connect(serial, service, timeout)
            if expired.is_set(): raise TimeoutError()
            yield sock
        except (OSError, ValueError) as exc:
            if expired.is_set() or isinstance(exc, TimeoutError):
                raise ValueError('ADB 操作超时，请检查手机连接后重试') from exc
            if isinstance(exc, OSError):
                raise ValueError('现有 ADB 连接不可用，请打开原连接工具或重新连接手机后刷新') from exc
            raise
        finally:
            timer.cancel()
            if sock: sock.close()

    def devices(self):
        with self.operation(service='host:devices-l', timeout=1) as sock:
            return read_string(sock).decode('utf-8', 'replace')

    def spawn(self, serial, *args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE):
        if not args or args[0] != 'shell': raise ValueError('不支持此 ADB 流式命令')
        try:
            sock = self.connect(serial, 'shell,v2,raw:' + shell_command(args[1:]))
        except OSError as exc: raise ValueError('现有 ADB 连接已中断，请刷新设备后重试') from exc
        sock.settimeout(None)
        try: return ShellProcess(sock, stdout, stderr)
        except Exception: sock.close(); raise

    def run(self, serial, *args, timeout=25, binary=False):
        if not args: raise ValueError('ADB 命令为空')
        command, *params = args
        output = b''
        if command in ('push', 'pull') and len(params) == 2:
            self.transfer(serial, command, *params, timeout=timeout)
        elif command == 'forward' and len(params) == 2:
            remove = params[0] == '--remove'
            service = ('killforward:' + params[1]) if remove else ('forward:' + ';'.join(params))
            with self.operation(service=f'host-serial:{serial}:{service}', timeout=timeout) as sock:
                check_status(sock)  # Forwarding has separate connect/status replies.
                if not remove and params[0] == 'tcp:0': output = read_string(sock)
        elif command == 'exec-out':
            with self.operation(serial, 'exec:' + shell_command(params), timeout) as sock:
                chunks = []; size = 0
                while chunk := sock.recv(65536):
                    size += len(chunk)
                    if size > 64 * 1024 * 1024: raise ValueError('ADB 输出超过 64 MB')
                    chunks.append(chunk)
                output = b''.join(chunks)
        elif command in ('shell', 'uninstall'):
            if command == 'uninstall': params = ['pm', 'uninstall', *params]
            with self.operation(serial, 'shell,v2,raw:' + shell_command(params), timeout) as sock:
                chunks = []; errors = bytearray(); size = 0
                for kind, data in shell_frames(sock):
                    size += len(data)
                    if size > 64 * 1024 * 1024: raise ValueError('ADB 输出超过 64 MB')
                    if kind == 1: chunks.append(data)
                    elif kind == 2: errors.extend(data[:max(0, 65536 - len(errors))])
                    elif data[0]: raise ValueError(errors.decode('utf-8', 'replace')[:600] or f'ADB 命令失败（{data[0]}）')
                output = b''.join(chunks)
        else: raise ValueError('不支持此 ADB 兼容连接命令')
        return output if binary else output.decode('utf-8', 'replace')

    def transfer(self, serial, direction, source, target, timeout):
        def send(sock, kind, data): sock.sendall(kind + struct.pack('<I', len(data)) + data)
        def response(sock):
            kind, size = struct.unpack('<4sI', read_exact(sock, 8))
            if kind == b'FAIL':
                if size > 65536: raise ValueError('ADB 文件传输错误响应过大')
                raise ValueError(read_exact(sock, size).decode('utf-8', 'replace')[:600])
            return kind, size
        with self.operation(serial, 'sync:', timeout) as sock:
            if direction == 'push':
                path = Path(source)
                send(sock, b'SEND', (target + ',33188').encode('utf-8'))
                with path.open('rb') as stream:
                    while chunk := stream.read(65536): send(sock, b'DATA', chunk)
                sock.sendall(b'DONE' + struct.pack('<I', int(path.stat().st_mtime)))
                if response(sock)[0] != b'OKAY': raise ValueError('ADB 文件发送失败')
            else:
                path = Path(target)
                temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.part')
                try:
                    send(sock, b'RECV', source.encode('utf-8'))
                    with temp.open('xb') as stream:
                        while True:
                            kind, size = response(sock)
                            if kind == b'DONE': break
                            if kind != b'DATA' or size > 65536: raise ValueError('ADB 文件数据块无效')
                            stream.write(read_exact(sock, size))
                    os.replace(temp, path)
                finally:
                    temp.unlink(missing_ok=True)
