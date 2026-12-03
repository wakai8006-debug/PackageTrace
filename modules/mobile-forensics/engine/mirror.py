"""scrcpy 4.1 video/control adapter. One explicit device, no desktop clipboard reads.

Wire format follows Genymobile/scrcpy v4.1 (Apache-2.0), not its unstable master.
The unmodified upstream server is bundled separately with its license and hashes.
"""
from __future__ import annotations
import asyncio
from collections import deque
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import queue
import re
import secrets
import socket
import struct
import subprocess
import threading
import time
import uuid

from mobile import now
from video_capture import VideoFrames, BUFFER_LIMIT

SERVER_SHA256 = 'deacb991ed2509715160ffdc7907e47b4160eb30d1566217e9047fd5b8850cae'
MAX_PACKET = 8 * 1024 * 1024
KEYS = {'back': 4, 'home': 3, 'recent': 187, 'volumeUp': 24, 'volumeDown': 25,
        'enter': 66, 'backspace': 67, 'tab': 61, 'escape': 111, 'delete': 112,
        'left': 21, 'right': 22, 'up': 19, 'down': 20}


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high: raise ValueError('控制参数超出范围')
    return value


def control_packet(event):
    kind = event.get('type')
    if kind == 'key':
        name = event.get('key')
        key = KEYS.get(name) if isinstance(name, str) else None
        if key is None: raise ValueError('不支持的手机按键')
        return struct.pack('>BBIII', 0, 0, key, 0, 0) + struct.pack('>BBIII', 0, 1, key, 0, 0)
    if kind == 'text':
        text = event.get('text')
        if not isinstance(text, str) or not text or len(text.encode('utf-8')) > 4096: raise ValueError('请输入不超过 4096 字节的文字')
        data = text.encode('utf-8')
        # Explicitly requested paste only; never read/synchronize either clipboard.
        return struct.pack('>BQBI', 9, 0, 1, len(data)) + data
    if kind == 'rotate': return b'\x0b'
    if kind == 'displayPower':
        if type(event.get('on')) is not bool: raise ValueError('屏幕电源参数无效')
        return bytes((10, int(event['on'])))
    if kind not in ('touch', 'scroll'): raise ValueError('不支持的控制操作')
    w = integer(event.get('width'), 1, 8192); h = integer(event.get('height'), 1, 8192)
    x = integer(event.get('x'), 0, w - 1); y = integer(event.get('y'), 0, h - 1)
    if kind == 'touch':
        action = integer(event.get('action'), 0, 3)
        return struct.pack('>BBQiiHHHII', 2, action, (1 << 64) - 2, x, y, w, h,
                           65535 if action in (0, 2) else 0, 1 if action in (0, 1) else 0, 1 if action in (0, 2) else 0)
    values = []
    for key in ('horizontal', 'vertical'):
        value = event.get(key, 0)
        if type(value) not in (float, int) or not math.isfinite(value) or abs(value) > 16: raise ValueError('滚轮幅度无效')
        values.append(max(-32768, min(32767, round(value * 2048))))
    return struct.pack('>BiiHHhhI', 3, x, y, w, h, *values, 0)


class Session:
    def __init__(self, adb, server, serial, quality, read_only, audit):
        self.id = uuid.uuid4().hex; self.adb = adb; self.server = server; self.serial = serial
        self.quality = quality; self.read_only = read_only; self.audit = audit
        self.state = 'connecting'; self.message = '正在连接手机画面…'; self.width = self.height = 0
        self.device_name = ''; self.frames = 0; self.started_at = now(); self.created = time.monotonic()
        self.scid = secrets.randbits(31); self.remote = f'/data/local/tmp/packagetrace-scrcpy-{self.id}.jar'
        self.port = None; self.process = None; self.video = self.control = None
        self.stop_event = threading.Event(); self.cleaned = threading.Event()
        self.packets = queue.Queue(maxsize=128); self.control_lock = threading.RLock()
        self.claim_lock = threading.Lock(); self.claimed = False; self.touch = None
        self.video_frames = VideoFrames(); self.capture_users = 0; self.preview_wait_key = False; self.screen_off = False
        self.logs = deque(maxlen=12)
        self.thread = threading.Thread(target=self._run, daemon=True)

    def info(self, blocked=False):
        return {'id': self.id, 'serial': self.serial, 'state': self.state, 'message': self.message,
                'width': self.width, 'height': self.height, 'deviceName': self.device_name, 'frames': self.frames,
                'readOnly': self.read_only, 'controlBlocked': blocked, 'quality': self.quality, 'startedAt': self.started_at,
                'captureActive':self.capture_users > 0, 'screenOffRequested':self.screen_off}

    def _read(self, sock, size, deadline=None):
        data = bytearray()
        while len(data) < size:
            if self.stop_event.is_set(): raise InterruptedError()
            if deadline and time.monotonic() > deadline: raise TimeoutError('手机画面握手超时')
            if not self.claimed and not self.capture_users and time.monotonic() - self.created > 25: raise TimeoutError('未连接画面播放器，请重新开始投屏')
            try: part = sock.recv(size - len(data))
            except socket.timeout:
                if self.process and self.process.poll() is not None: raise ConnectionError('手机投屏服务已退出')
                continue
            if not part: raise ConnectionError('手机画面连接已断开，请检查 USB 连接后重连')
            data.extend(part)
        return bytes(data)

    def _offer(self, packet):
        self.video_frames.feed(packet)
        with self.claim_lock:
            if not self.claimed: return
            key = len(packet) >= 12 and bool(struct.unpack('>Q',packet[:8])[0] & (1 << 61))
            with self.packets.mutex: full = len(self.packets.queue) >= 120 or sum(map(len,self.packets.queue)) + len(packet) > BUFFER_LIMIT
            if full:
                while not self.packets.empty():
                    try: self.packets.get_nowait()
                    except queue.Empty: break
                self.preview_wait_key = True
            if self.preview_wait_key:
                if not key: return
                for header in self.video_frames.bootstrap()[:2]: self.packets.put_nowait(header)
                self.preview_wait_key = False
            self.packets.put_nowait(packet)

    def _log_output(self):
        try:
            for raw in self.process.stdout:
                self.logs.append(raw.decode('utf-8', errors='replace').strip()[:500])
        except (ValueError, OSError): pass

    def _run(self):
        try:
            self.adb.run(self.serial, 'push', str(self.server), self.remote, timeout=10)
            if self.stop_event.is_set(): return
            result = self.adb.run(self.serial, 'forward', 'tcp:0', f'localabstract:scrcpy_{self.scid:08x}').strip()
            if not result.isdigit() or not 1 <= int(result) <= 65535: raise ValueError('ADB 未返回有效的本地投屏端口')
            self.port = int(result)
            command = ['shell', f'CLASSPATH={self.remote}', 'app_process', '/',
                       'com.genymobile.scrcpy.Server', '4.1', f'scid={self.scid:08x}', 'log_level=warn', 'audio=false',
                       'video_codec=h264', 'tunnel_forward=true', 'control=true', 'clipboard_autosync=false',
                       'cleanup=true', 'power_on=false', 'stay_awake=true', 'video_codec_options=i-frame-interval=2', 'send_device_meta=true', 'send_stream_meta=true',
                       'send_frame_meta=true', 'send_dummy_byte=true', f'max_size={self.quality}', 'max_fps=30', 'video_bit_rate=4000000']
            self.process = self.adb.spawn(self.serial, *command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            threading.Thread(target=self._log_output, daemon=True).start()
            deadline = time.monotonic() + 15
            while not self.stop_event.is_set():
                candidate = None
                try:
                    candidate = socket.create_connection(('127.0.0.1', self.port), timeout=.5)
                    candidate.settimeout(.5)
                    if self._read(candidate, 1, deadline) != b'\0': raise ValueError('scrcpy 握手不匹配')
                    self.video = candidate; break
                except (ConnectionError, OSError):
                    if candidate: candidate.close()
                    if time.monotonic() >= deadline: raise TimeoutError('无法连接手机投屏服务，请检查 USB 调试授权')
                    if self.process.poll() is not None: raise ValueError('手机投屏服务启动失败：' + ' '.join(self.logs)[-600:])
                    self.stop_event.wait(.1)
            if self.stop_event.is_set(): return
            self.control = socket.create_connection(('127.0.0.1', self.port), timeout=2)
            self.control.settimeout(2)
            self.device_name = self._read(self.video, 64, deadline).split(b'\0')[0].decode('utf-8', errors='replace')
            codec = self._read(self.video, 4, deadline)
            if codec != b'h264': raise ValueError('手机没有提供 H.264 画面，请降低清晰度后重试')
            self._offer(codec)
            self.state = 'live'; self.message = '实时画面已连接'
            self.audit('connected', self)
            while not self.stop_event.is_set():
                header = self._read(self.video, 12)
                flags, value, size = struct.unpack('>III', header)
                if flags & 0x80000000:
                    if not 1 <= value <= 8192 or not 1 <= size <= 8192: raise ValueError('画面尺寸无效')
                    self.release_touch()
                    self.width, self.height = value, size
                    self._offer(header)
                else:
                    if size <= 0 or size > MAX_PACKET: raise ValueError('画面数据包大小无效')
                    packet = self._read(self.video, size)
                    self._offer(header + packet)
                    if not flags & 0x40000000: self.frames += 1
        except Exception as ex:
            if not self.stop_event.is_set():
                self.state = 'error'; self.message = str(ex)[:700] or '手机连接中断'
        finally:
            self.stop_event.set()
            self.video_frames.close()
            if self.state != 'error': self.state = 'stopped'; self.message = '投屏已断开'
            try:
                self._cleanup()
                self.audit('disconnected', self)
            finally: self.cleaned.set()

    def send(self, event):
        packet = control_packet(event)
        with self.control_lock:
            if self.state != 'live' or not self.control or self.stop_event.is_set(): raise ValueError('画面尚未连接')
            if event.get('type') in ('touch', 'scroll'):
                if (event['width'], event['height']) != (self.width, self.height): raise ValueError('屏幕方向已改变，请等待画面更新')
            try: self.control.sendall(packet)
            except OSError: raise ValueError('手机控制连接已断开，请重新投屏')
            if event.get('type') == 'touch': self.touch = dict(event) if event['action'] in (0, 2) else None
            if event.get('type') == 'displayPower': self.screen_off = not event['on']

    def release_touch(self):
        with self.control_lock:
            if self.touch and self.control:
                try: self.control.sendall(control_packet({**self.touch, 'action': 3}))
                except OSError: pass
            self.touch = None

    def stop(self):
        self.release_touch()
        with self.control_lock:
            if self.screen_off and self.control:
                try: self.control.sendall(control_packet({'type':'displayPower','on':True}))
                except OSError: pass
                self.screen_off = False
        self.stop_event.set()
        for sock in (self.video, self.control):
            if sock:
                try: sock.shutdown(socket.SHUT_RDWR)
                except OSError: pass

    def _cleanup(self):
        self.release_touch()
        for sock in (self.video, self.control):
            if sock: sock.close()
        if self.process:
            try:
                try: self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.terminate()
                    try: self.process.wait(timeout=2)
                    except subprocess.TimeoutExpired: self.process.kill(); self.process.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired): pass
            finally:
                if self.process.stdout: self.process.stdout.close()
        if self.port:
            try: self.adb.run(self.serial, 'forward', '--remove', f'tcp:{self.port}', timeout=3)
            except Exception: pass
        try: self.adb.run(self.serial, 'shell', 'rm', '-f', self.remote, timeout=3)
        except Exception: pass

    def claim(self):
        with self.claim_lock:
            if self.claimed: raise ValueError('此投屏已有播放器，请断开后重连')
            self.claimed = True
            self.preview_wait_key = False
            while not self.packets.empty(): self.packets.get_nowait()
            if self.video_frames.width:
                with self.video_frames.condition: packets = self.video_frames.bootstrap()
                self.packets.put_nowait(b'h264')
                if len(packets) < 120:
                    for packet in packets: self.packets.put_nowait(packet)
                else: self.preview_wait_key = True

    async def stream(self):
        try:
            while not self.stop_event.is_set() or not self.packets.empty():
                try: packet = self.packets.get_nowait()
                except queue.Empty: await asyncio.sleep(.015); continue
                yield packet
        finally:
            with self.claim_lock:
                self.claimed = False
                if not self.capture_users: self.stop()


class Mirror:
    def __init__(self, engine, tools):
        self.engine = engine; self.tools = Path(tools); self.session = None
        engine.capture = self

    def audit(self, action, session):
        # Lifecycle only. Neither typed text nor phone clipboard contents are persisted.
        row = {'time': now(), 'action': 'mirror.' + action, 'session': session.id, 'serial': session.serial}
        if getattr(session,'provenance',None): row['source']=session.provenance; row['message']=session.message
        with (self.engine.root / 'device-actions.jsonl').open('a', encoding='utf-8') as output:
            output.write(json.dumps(row, ensure_ascii=False) + '\n')

    def blocked(self, serial):
        if self.engine.chats and self.engine.chats.blocked(serial): return True
        return any(r['serial'] == serial and r['kind'] in ('scroll', 'longshot') and r['status'] in ('queued', 'running', 'stopping') for r in self.engine.jobs())

    def status(self):
        session = self.session
        return {'available': (self.tools / 'scrcpy-server').is_file(), 'version': '4.1',
                'session': session.info(self.blocked(session.serial)) if session else None}

    def start(self, options):
        serial = options.get('serial', '')
        if not isinstance(serial, str) or not re.fullmatch(r'[A-Za-z0-9._:\-]{1,160}', serial): raise ValueError('请先选择已授权设备')
        quality = integer(options.get('quality', 1280), 640, 1920)
        if quality not in (720, 1280, 1920): raise ValueError('请选择受支持的清晰度')
        if type(options.get('readOnly', False)) is not bool: raise ValueError('控制设置无效')
        with self.engine.lock:
            if self.session and not self.session.cleaned.is_set(): raise ValueError('请先断开当前投屏，再连接其他设备')
            device=self.engine.sources.require(serial)
            if device.get('sourceType')=='windows-mirror':
                from window_source import create_window_session
                self.session=create_window_session(device,self.audit,self.engine.sources.controls.get(serial))
                self.audit('start',self.session);self.session.thread.start()
                return self.status()
            server = self.tools / 'scrcpy-server'
            if not server.is_file() or hashlib.sha256(server.read_bytes()).hexdigest() != SERVER_SHA256: raise ValueError('scrcpy 核心缺失或校验不符，请重新完整解压发行包')
            self.session = Session(self.engine.adb, server, serial, quality, options.get('readOnly', False), self.audit)
            self.audit('start', self.session); self.session.thread.start()
            return self.status()

    def get(self, session_id):
        if not self.session or self.session.id != session_id: raise ValueError('投屏会话已结束，请重新连接')
        return self.session

    def stop(self, session_id):
        with self.engine.lock:
            session = self.get(session_id)
            if not session.capture_users: session.stop()
        return self.status()

    @contextmanager
    def acquire(self, serial, quality=1280):
        with self.engine.lock:
            session = self.session
            if not session or session.cleaned.is_set():
                self.start({'serial':serial, 'quality':quality, 'readOnly':False})
                session = self.session
            if session.serial != serial: raise ValueError('请先断开另一台手机的投屏')
            if session.stop_event.is_set(): raise ValueError('投屏正在重新连接，请稍后重试')
            with session.claim_lock: session.capture_users += 1
        try: yield session
        finally:
            with session.claim_lock:
                session.capture_users -= 1
                if not session.capture_users and not session.claimed: session.stop()

    def swipe(self, session, image, options, stop):
        x = image.width // 2; start = int(image.height*.82); end = max(1,start-int(image.height*options['swipeRatio']))
        if 'regionTop' in options:
            start=int(image.height*options['regionBottom'])
            region_height=image.height*(options['regionBottom']-options['regionTop'])
            distance=min(image.height*options['swipeRatio'],region_height*.7)
            end=max(int(image.height*options['regionTop']),start-int(distance))
        if options.get('direction','up') == 'down': start,end = end,start
        if session.serial.startswith('window:'):
            return session.auto_swipe(image,x,start,end,stop)
        def event(action, y): return {'type':'touch','action':action,'x':x,'y':int(y),'width':image.width,'height':image.height}
        if stop.is_set(): return
        position=start
        try:
            session.send(event(0,start))
            for step in range(1,13):
                if stop.wait(.45/12): break
                position=start+(end-start)*step/12
                session.send(event(2,position))
            session.send(event(1,position))
        finally: session.release_touch()

    def control(self, session_id, event):
        with self.engine.lock:
            session = self.get(session_id)
            if event.get('type') == 'release': session.release_touch(); return {'ok': True}
            if session.read_only: raise ValueError('当前为只读预览，请开启电脑控制')
            if self.blocked(session.serial): session.release_touch(); raise ValueError('自动滚屏采集期间暂停手动控制')
            session.send(event)
        return {'ok': True}

    def mode(self, session_id, read_only):
        if type(read_only) is not bool: raise ValueError('控制设置无效')
        with self.engine.lock:
            if not read_only and self.get(session_id).serial.startswith('window:'): raise ValueError('外部投屏为只读采集，请在手机或原投屏软件中操作')
            session = self.get(session_id); session.release_touch(); session.read_only = read_only
        return self.status()

    def start_job(self, options):
        with self.engine.lock:
            if self.session and self.session.serial == options.get('serial') and options.get('kind') in ('scroll', 'longshot'):
                self.session.release_touch()
            return self.engine.start(options)

    def save_settings(self, adb_path):
        with self.engine.lock:
            if self.session and not self.session.cleaned.is_set(): raise ValueError('请先断开实时投屏，再修改 ADB 设置')
            self.engine.save_settings(adb_path)

    def shutdown(self, wait=True):
        if self.session:
            self.session.stop()
            if wait: self.session.thread.join(2)
