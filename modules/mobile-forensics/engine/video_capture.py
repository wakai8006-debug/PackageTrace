"""PC-side scrcpy frame capture and lossless, fragmented MP4 recording."""
from collections import deque
from fractions import Fraction
import io
from pathlib import Path
import queue
import shutil
import struct
import threading
import time

import av

TIME_BASE = Fraction(1, 1000000)
SESSION = 1 << 63
CONFIG = 1 << 62
KEY = 1 << 61
PTS_MASK = KEY - 1
BUFFER_LIMIT = 32 * 1024 * 1024


class PacketBuffer:
    def __init__(self):
        self.items = deque(); self.size = 0; self.closed = False; self.error = ''
        self.condition = threading.Condition()

    def put(self, data):
        with self.condition:
            if self.closed: return
            if self.size + len(data) > BUFFER_LIMIT or len(self.items) >= 512:
                self.error = '电脑写入视频跟不上，已保留已接收片段，请降低投屏清晰度'
                self.closed = True
            else: self.items.append(data); self.size += len(data)
            self.condition.notify_all()

    def get(self, timeout=.25):
        with self.condition:
            if not self.items and not self.closed: self.condition.wait(timeout)
            if self.items:
                item = self.items.popleft(); self.size -= len(item); return item
            if self.error: raise ValueError(self.error)
            if self.closed: return None
            raise queue.Empty()

    def close(self):
        with self.condition: self.closed = True; self.condition.notify_all()


class VideoFrames:
    def __init__(self):
        self.condition = threading.Condition()
        self.source = 'scrcpy-video'; self.provenance = None
        self.width = self.height = 0
        self.config = b''; self.gop = []; self.size = 0; self.pts = None
        self.closed = False; self.subscribers = set()
        self.last_frame_received = None

    def bootstrap(self):
        packets = [struct.pack('>Q I', SESSION | self.width, self.height)]
        if self.config: packets.append(struct.pack('>QI', CONFIG, len(self.config)) + self.config)
        return packets + list(self.gop)

    def feed(self, raw):
        if raw == b'h264': return
        flags, size = struct.unpack('>QI', raw[:12])
        with self.condition:
            if flags & SESSION:
                self.width = flags & 0xffffffff; self.height = size
                self.config = b''; self.gop = []; self.size = 0; self.pts = None
            elif flags & CONFIG:
                # A new SPS starts a configuration; a separate PPS extends it.
                payload = raw[12:]
                if any(payload[i:i+3] == b'\0\0\1' and payload[i+3] & 31 == 7 for i in range(max(0, len(payload)-3))):
                    self.config = payload
                    self.gop = []; self.size = 0
                else: self.config += payload
                if len(self.config) > 1024 * 1024: raise ValueError('视频配置数据过大')
            else:
                if flags & KEY: self.gop = []; self.size = 0
                if flags & KEY or self.gop:
                    self.gop.append(raw); self.size += len(raw)
                    if self.size > BUFFER_LIMIT: self.gop = []; self.size = 0
                self.pts = flags & PTS_MASK
                self.last_frame_received = time.monotonic()
            for subscriber in self.subscribers: subscriber.put(raw)
            self.condition.notify_all()

    def subscribe(self):
        with self.condition:
            subscriber = PacketBuffer()
            for packet in self.bootstrap(): subscriber.put(packet)
            if self.closed: subscriber.close()
            else: self.subscribers.add(subscriber)
            return subscriber

    def unsubscribe(self, subscriber):
        with self.condition: self.subscribers.discard(subscriber); subscriber.close()

    def snapshot(self, stop, timeout=15):
        deadline = time.monotonic() + timeout
        with self.condition:
            while not self.gop or not self.config:
                if self.closed: raise ValueError('投屏已中断，无法获取当前画面')
                if stop.is_set(): raise InterruptedError('采集已停止')
                if time.monotonic() >= deadline: raise ValueError('等待投屏画面超时，请确认手机已解锁并降低清晰度后重试')
                self.condition.wait(.1)
            if self.closed: raise ValueError('投屏已中断，不能将旧画面作为新截图')
            if self.provenance and self.last_frame_received is not None and time.monotonic()-self.last_frame_received > 2:
                raise ValueError('外部窗口超过 2 秒没有新帧，请核对手机投屏；未将旧画面保存为新截图')
            config, packets, pts = self.config, list(self.gop), self.pts
        codec = av.CodecContext.create('h264', 'r'); codec.extradata = config
        latest = None
        for raw in packets:
            for frame in codec.decode(av.Packet(raw[12:])): latest = frame
        for frame in codec.decode(None): latest = frame
        if latest is None: raise ValueError('电脑尚未解码出有效画面')
        image = latest.to_image(); output = io.BytesIO(); image.save(output, format='PNG')
        meta={'source':self.source, 'framePtsUs':pts, 'width':image.width, 'height':image.height}
        if self.provenance: meta['provenance']=dict(self.provenance)
        return output.getvalue(), image, meta

    def close(self):
        with self.condition:
            self.closed = True
            for subscriber in self.subscribers: subscriber.close()
            self.condition.notify_all()


class Mp4Recorder:
    """Original H.264 packets are muxed on the PC, never encoded or saved on Android.

    Rotation/reconnection creates independent playable parts. Fragmented MP4
    keeps previously flushed fragments usable after an unexpected interruption.
    """
    def __init__(self, directory, finished):
        self.directory = Path(directory); self.finished = finished
        self.provenance = None
        self.width = self.height = 0; self.config = b''
        self.output = self.stream = self.path = self.pending = None
        self.index = 0; self.frames = 0; self.total_frames = 0
        self.first_pts = self.last_pts = None
        self.last_delta = 66667
        self.started = self.last_received = None
        self.disk_checked = 0

    def feed(self, raw):
        flags, size = struct.unpack('>QI', raw[:12]); payload = raw[12:]
        if flags & SESSION:
            self.close(); self.width = flags & 0xffffffff; self.height = size; self.config = b''; return
        if flags & CONFIG:
            self.close()
            if any(payload[i:i+3] == b'\0\0\1' and payload[i+3] & 31 == 7 for i in range(max(0,len(payload)-3))): self.config = payload
            else: self.config += payload
            return
        pts = flags & PTS_MASK; key = bool(flags & KEY)
        if self.output and (pts <= self.last_pts or (key and pts-self.first_pts >= 300000000)): self.close()
        if not self.output:
            if not key or not self.config or not self.width or not self.height: return
            self.index += 1; self.path = self.directory / f'recording-{self.index:04}.mp4'
            self.output = av.open(str(self.path), 'w', format='mp4', options={
                'movflags':'frag_keyframe+empty_moov+default_base_moof', 'frag_duration':'1000000', 'flush_packets':'1'})
            self.stream = self.output.add_mux_stream('h264', rate=30, width=self.width, height=self.height,
                                                     time_base=TIME_BASE, extradata=self.config)
            self.first_pts = pts; self.started = time.time(); self.frames = 0
        if time.monotonic()-self.disk_checked > 2:
            self.disk_checked = time.monotonic()
            if shutil.disk_usage(self.directory).free < 64*1024*1024: raise ValueError('电脑磁盘剩余空间不足，录制已停止并保留现有片段')
        if self.pending:
            self.last_delta = max(1, pts-self.last_pts)
            self.pending.duration = max(1, pts-self.last_pts); self.output.mux(self.pending)
        packet = av.Packet((self.config if key else b'') + payload)
        packet.pts = packet.dts = pts-self.first_pts; packet.time_base = TIME_BASE
        packet.is_keyframe = key; packet.stream = self.stream
        self.pending = packet; self.last_pts = pts; self.last_received = time.monotonic()
        self.frames += 1; self.total_frames += 1

    def close(self):
        if not self.output: return
        output, self.output = self.output, None
        error = None
        try:
            if self.pending:
                self.pending.duration = min(250000,self.last_delta) if self.provenance else max(33333, int((time.monotonic()-self.last_received)*1000000))
                output.mux(self.pending)
        except Exception as exc: error = exc
        finally:
            try: output.close()
            except Exception as exc: error = error or exc
            self.pending = None; self.stream = None
        if self.path and self.path.exists() and self.path.stat().st_size:
            meta={'source':'scrcpy-h264', 'computerRecorded':True, 'losslessRemux':True,
                'width':self.width, 'height':self.height, 'frames':self.frames, 'firstPtsUs':self.first_pts,
                'lastPtsUs':self.last_pts, 'wallStartedAt':self.started, 'wallFinishedAt':time.time(), 'incomplete':bool(error)}
            if self.provenance:
                meta.update(source=self.provenance['source'], losslessRemux=False, computerEncoded=True, provenance=dict(self.provenance))
            self.finished(self.path, meta)
        self.frames = 0
        if error: raise error
