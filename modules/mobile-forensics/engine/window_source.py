"""Explicitly selected Windows mirroring window -> PC H.264 capture.

This is NOT an iOS/HDC USB protocol or a phone identity verifier. The operator
supplies the platform/identity; Windows Graphics Capture supplies the pixels.
Never fall back to the desktop or a similarly named window on disconnection.
"""
from __future__ import annotations
import ctypes
from ctypes import wintypes as wt
import io
import queue
import struct
import sys
import threading
import time
from fractions import Fraction

import av
from PIL import Image
from video_capture import SESSION, CONFIG, KEY, TIME_BASE

# NumPy/OpenCV DLL initialization must happen before the ASGI thread pool starts.
# Loading them for the first time inside an HTTP worker can stall on Windows.
try:
    from windows_capture import WindowsCapture
except ImportError:
    WindowsCapture = None


def window_info(hwnd):
    if sys.platform != 'win32': raise ValueError('投屏窗口接入需要 Windows 10 1903 或更新版本')
    u = ctypes.WinDLL('user32', use_last_error=True)
    u.IsWindow.argtypes = [wt.HWND]; u.IsWindowVisible.argtypes = [wt.HWND]
    u.IsIconic.argtypes = [wt.HWND]
    u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    u.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    if not u.IsWindow(hwnd) or not u.IsWindowVisible(hwnd): raise ValueError('所选投屏窗口已关闭或不可见，请重新选择')
    title = ctypes.create_unicode_buffer(512); cls = ctypes.create_unicode_buffer(256); pid = wt.DWORD()
    u.GetWindowTextW(hwnd, title, 512); u.GetClassNameW(hwnd, cls, 256); u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not title.value: raise ValueError('请选择有标题的投屏窗口')
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]; k.OpenProcess.restype = wt.HANDLE
    k.CloseHandle.argtypes = [wt.HANDLE]
    k.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
    process = k.OpenProcess(0x1000, False, pid.value)
    if not process: raise ValueError('无法验证窗口所属进程，请使用同一用户权限打开投屏软件')
    times = [wt.FILETIME() for _ in range(4)]
    try:
        if not k.GetProcessTimes(process, *[ctypes.byref(x) for x in times]): raise ValueError('无法核对投屏窗口进程')
    finally: k.CloseHandle(process)
    return {'hwnd': int(hwnd), 'pid': pid.value, 'processStarted': (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime,
            'class': cls.value, 'title': title.value, 'minimized': bool(u.IsIconic(hwnd))}


def same_window(expected):
    actual = window_info(expected['hwnd'])
    if any(actual[k] != expected[k] for k in ('hwnd', 'pid', 'processStarted', 'class')):
        raise ValueError('原投屏窗口已失效；不会自动改采另一窗口，请重新选择')
    if actual['minimized']: raise ValueError('投屏窗口已最小化，暂停采集；请恢复窗口')
    return actual


def list_windows():
    if sys.platform != 'win32': return []
    rows = []
    callback_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    @callback_type
    def visit(hwnd, _):
        try:
            row = window_info(hwnd)
            if row['class'] not in ('Shell_TrayWnd', 'Progman', 'WorkerW'): rows.append(row)
        except ValueError: pass
        return True
    ctypes.windll.user32.EnumWindows(visit, 0)
    return rows


class WindowGrabber:
    """Keep one fresh frame; never synthesize updates from the previous frame."""
    def __init__(self, identity):
        same_window(identity)
        if WindowsCapture is None: raise ValueError('窗口采集组件缺失，请完整解压新版发行包')
        self.frames = queue.Queue(1); self.closed = threading.Event(); self.error = None
        self.identity = identity; self.dropped = 0
        self.capture = WindowsCapture(window_hwnd=identity['hwnd'], cursor_capture=False,
                                      draw_border=True, secondary_window=False, minimum_update_interval=66)
        @self.capture.event
        def on_frame_arrived(frame, control):
            if self.closed.is_set(): control.stop(); return
            try:
                # Native mapped storage expires after callback. Own our copy.
                value = (frame.frame_buffer.copy(), frame.timespan)
                try: self.frames.put_nowait(value)
                except queue.Full:
                    try: self.frames.get_nowait(); self.dropped += 1
                    except queue.Empty: pass
                    self.frames.put_nowait(value)
            except Exception as exc: self.error = exc; self.closed.set(); control.stop()
        @self.capture.event
        def on_closed(): self.closed.set()
        try: self.control = self.capture.start_free_threaded()
        except Exception as exc: raise ValueError('Windows 无法采集所选窗口，请检查系统版本、显卡驱动或窗口保护设置') from exc

    def read(self, timeout=.25):
        same_window(self.identity)
        if self.error: raise ValueError('窗口画面接收失败：' + str(self.error)[:160])
        if self.closed.is_set(): raise ValueError('所选投屏窗口已停止提供画面')
        return self.frames.get(timeout=timeout)

    def close(self):
        self.closed.set(); self.control.stop()


def capture_preview(identity):
    source = WindowGrabber(identity)
    try:
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            try: array, _ = source.read(.25); break
            except queue.Empty: continue
        else: raise ValueError('窗口没有提供画面，请先完成手机投屏；受保护窗口可能无法采集')
        image = Image.fromarray(array[:, :, [2, 1, 0]])
        if image.width > 8192 or image.height > 8192: raise ValueError('窗口尺寸过大')
        result = io.BytesIO(); image.save(result, 'PNG')
        return result.getvalue(), image.size
    finally: source.close()


def crop_rect(value, width, height):
    if not isinstance(value, dict): raise ValueError('请在预览中框选完整手机画面')
    parts = [value.get(k) for k in ('x', 'y', 'width', 'height')]
    if any(type(x) is not int for x in parts): raise ValueError('画面选区必须使用整数像素')
    x, y, w, h = parts
    if min(x, y) < 0 or min(w, h) < 32 or x+w > width or y+h > height: raise ValueError('画面选区超出窗口或过小')
    # H.264 4:2:0 needs even dimensions. Reject rather than silently trim evidence.
    if w % 2 or h % 2: raise ValueError('选区宽高需为偶数像素，请微调选区；不会自动裁掉边缘')
    return x, y, w, h


def h264_config(raw):
    starts = []; i = 0
    while i < len(raw)-3:
        n = 4 if raw[i:i+4] == b'\0\0\0\1' else 3 if raw[i:i+3] == b'\0\0\1' else 0
        if n: starts.append((i, i+n)); i += n
        else: i += 1
    return b''.join(raw[pos:starts[j+1][0] if j+1 < len(starts) else len(raw)]
                    for j, (pos, nal) in enumerate(starts) if nal < len(raw) and raw[nal] & 31 in (7, 8))


class WindowEncoder:
    def __init__(self, width, height, offer):
        self.offer = offer; self.width = width; self.height = height; self.origin = None; self.previous = -1
        self.codec = av.CodecContext.create('libx264', 'w')
        self.codec.width = width; self.codec.height = height; self.codec.pix_fmt = 'yuv420p'
        self.codec.time_base = TIME_BASE; self.codec.framerate = Fraction(15, 1)
        self.codec.options = {'preset':'ultrafast', 'tune':'zerolatency', 'crf':'16',
                              'x264-params':'keyint=30:scenecut=0:repeat-headers=1'}
        self.configured = False
        offer(b'h264'); offer(struct.pack('>QI', SESSION | width, height))

    def feed(self, image, timestamp):
        if self.origin is None: self.origin = timestamp
        pts = max(self.previous + 1, (timestamp-self.origin)//10)  # WGC: 100ns, stream: us
        frame = av.VideoFrame.from_ndarray(image, format='bgra'); frame.pts = pts; frame.time_base = TIME_BASE
        for packet in self.codec.encode(frame):
            raw = bytes(packet)
            if not self.configured:
                config = h264_config(raw)
                if not config: raise ValueError('电脑视频编码器未生成 H.264 配置')
                self.offer(struct.pack('>QI', CONFIG, len(config)) + config); self.configured = True
            self.offer(struct.pack('>QI', (KEY if packet.is_keyframe else 0) | int(packet.pts), len(raw)) + raw)
        self.previous = pts


def create_window_session(profile, audit, controller=None):
    # Import lazily: native WGC dependency must not interfere with ADB startup.
    from mirror import Session
    class WindowSession(Session):
        def __init__(self):
            super().__init__(None, None, profile['serial'], max(profile['crop']['width'], profile['crop']['height']), controller is None, audit)
            self.scroll_controller=controller
            self.device_name = profile['model']; self.provenance = profile['provenance']
            self.video_frames.source = 'windows-mirror-frame'
            self.video_frames.provenance = self.provenance

        def info(self, blocked=False):
            return {**super().info(blocked), 'capabilities':profile['capabilities'], 'provenance':self.provenance,
                    'platform':profile['platform']}

        def send(self, event): raise ValueError('此通道仅采集电脑投屏画面，请在手机或原投屏软件中操作')
        def auto_swipe(self, image, x, start, end, stop):
            if not self.scroll_controller: raise ValueError('尚未连接自动翻页控制通道')
            same_window(profile['window'])
            if self.state!='live' or self.stop_event.is_set(): raise ValueError('画面已断开，停止发送翻页手势')
            self.scroll_controller.swipe(image.size,x,start,end,stop)
        def release_touch(self): pass
        def stop(self): self.stop_event.set()
        def _run(self):
            grabber = None
            try:
                grabber = WindowGrabber(profile['window'])
                x, y, w, h = crop_rect(profile['crop'], *profile['windowSize'])
                encoder = WindowEncoder(w, h, self._offer)
                self.width = w; self.height = h; last = time.monotonic()
                while not self.stop_event.is_set():
                    try: array, timestamp = grabber.read(.25)
                    except queue.Empty:
                        if time.monotonic()-last > 5: raise ValueError('窗口超过 5 秒未提供新帧；已暂停并记录缺口，请核对投屏连接')
                        continue
                    if (array.shape[1], array.shape[0]) != tuple(profile['windowSize']):
                        raise ValueError('投屏窗口尺寸已改变，选区失效；请结束本次采集并重新框选')
                    encoder.feed(array[y:y+h, x:x+w].copy(), timestamp)
                    last = time.monotonic(); self.frames += 1
                    self.provenance['receiverDroppedFrames'] = grabber.dropped
                    if self.state != 'live':
                        self.state = 'live'; self.message = '电脑投屏窗口已接入 · '+('翻页控制已连接，请先试翻页' if self.scroll_controller else '只读采集'); self.audit('connected', self)
                    if not self.claimed and not self.capture_users and time.monotonic()-self.created > 25: break
            except Exception as exc:
                if not self.stop_event.is_set(): self.state = 'error'; self.message = str(exc)[:700]
            finally:
                self.stop_event.set(); self.video_frames.close()
                if self.state != 'error': self.state = 'stopped'; self.message = '窗口采集已断开'
                try:
                    if grabber: grabber.close()
                    self.audit('disconnected', self)
                finally: self.cleaned.set()
    return WindowSession()
