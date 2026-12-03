"""Reuse an existing ADB server without restarting it; otherwise own a private server."""
import os
from pathlib import Path
import re
import socket
import sys
import threading
import time
from adb_owned import LocalAdbServer


def module_directory():
    return Path(sys.executable).parent.parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent


def candidate_ports():
    # Only PackageTrace's packaged foreground servers are discovered at nonstandard ports.
    import psutil
    modules = module_directory().parent
    trusted = {(modules/name/'tools'/'adb.exe').resolve() for name in ('network-forensics', 'mobile-forensics')}
    ports = [5037]
    for process in psutil.process_iter(['name', 'exe', 'cmdline']):
        try:
            info = process.info
            if str(info['name']).lower() != 'adb.exe' or Path(info['exe'] or '').resolve() not in trusted: continue
            args = info['cmdline'] or []
            if 'nodaemon' not in args or '-L' not in args: continue
            match = re.fullmatch(r'tcp:(?:127\.0\.0\.1:)?([0-9]+)', args[args.index('-L')+1])
            if match and 1 <= int(match[1]) <= 65535: ports.append(int(match[1]))
        except (OSError, psutil.Error, IndexError): continue
    return list(dict.fromkeys(ports))


def server_devices(port):
    from devices import adb_command, exact
    with socket.create_connection(('127.0.0.1', port), timeout=.3) as sock:
        adb_command(sock, 'host:devices-l')
        size = int(exact(sock, 4), 16)
        if size > 65535: raise ValueError('ADB 响应异常')
        return exact(sock, size).decode(errors='replace').strip()


class AdbConnection:
    def __init__(self):
        binary = module_directory()/'tools'/'adb.exe'
        self.owned = LocalAdbServer(str(binary) if binary.is_file() else '')
        self.lock = threading.Lock(); self.port = None; self.checked = 0; self.closed = False

    def ensure(self, device=None):
        with self.lock:
            if self.closed: raise RuntimeError('ADB 连接管理已结束')
            if not device and self.port and time.monotonic()-self.checked < 5: return self.port
            available = []
            for port in candidate_ports():
                try:
                    devices = server_devices(port)
                    available.append((bool(devices), port))
                    if device and any(line.split()[0]==device for line in devices.splitlines() if line.split()):
                        return port
                except (OSError, ValueError, RuntimeError): continue
            if device and available:
                raise ValueError('现有 ADB 连接中未找到所选手机，请重新连接并识别。')
            # Preserve connections already owned by another module/tool, including pending authorization.
            self.port = next((port for has_devices, port in available if has_devices), None)
            if self.port is None:
                self.port = available[0][1] if available else self.owned.ensure()
            self.checked = time.monotonic()
            return self.port

    def close(self):
        with self.lock:
            self.closed = True
            self.owned.close()  # never kill-server, and never stop a reused server
