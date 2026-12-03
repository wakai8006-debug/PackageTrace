"""Independent ADB capture engine. All device actions pin an explicit serial."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import re
import queue
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile

from PIL import Image, ImageChops, ImageStat
from adb_runtime import LocalAdbServer, child_environment
from adb_shared import SharedAdb
from video_capture import Mp4Recorder

CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0

def module_directory():
    return Path(sys.executable).parent.parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent

def default_adb():
    bundled = module_directory() / 'tools' / 'adb.exe'
    return str(bundled) if bundled.is_file() else shutil.which('adb')


def now(): return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.' + uuid.uuid4().hex + '.tmp')
    with temp.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2); stream.flush(); os.fsync(stream.fileno())
    os.replace(temp, path)


def digest(path):
    with open(path, 'rb') as stream: return hashlib.file_digest(stream, 'sha256').hexdigest()


def similarity(a, b):
    if a.size != b.size: return 0
    difference = ImageChops.difference(a.convert('L').resize((96, 160)), b.convert('L').resize((96, 160)))
    return 1 - ImageStat.Stat(difference).mean[0] / 255


def stitch(images, target):
    """Estimate consecutive overlap, preserve ambiguous joins with a separator."""
    if not images: raise ValueError('没有可拼接的截图')
    base = images[0].copy().convert('RGB'); previous = base
    joins = []
    for current in images[1:]:
        current = current.convert('RGB')
        if current.width != previous.width: raise ValueError('屏幕方向或宽度变化，请分批拼接')
        width = 96
        h = max(48, round(previous.height * width / previous.width))
        p = previous.resize((width, h)).convert('L'); c = current.resize((width, h)).convert('L')
        best = (256.0, 0)
        for overlap in range(max(10, h // 8), int(h * .92)):
            score = ImageStat.Stat(ImageChops.difference(p.crop((0,h-overlap,width,h)), c.crop((0,0,width,overlap)))).mean[0]
            if score < best[0]: best = (score, overlap)
        trusted = best[0] <= 7
        pixels = round(best[1] * previous.height / h) if trusted else 0
        tail = current.crop((0,pixels,current.width,current.height))
        gap = 0 if trusted else 12
        if base.height + tail.height + gap > 60000: raise ValueError('长图高度超过 60000 像素，请减少每批张数')
        canvas = Image.new('RGB', (base.width, base.height + tail.height + gap), '#cec7e8')
        canvas.paste(base, (0,0)); canvas.paste(tail, (0,base.height+gap)); base = canvas
        joins.append({'overlapPixels': pixels, 'difference': round(best[0],3), 'needsReview': not trusted})
        previous = current
    base.save(target)
    return joins


class Adb:
    def __init__(self, binary, prefer_existing=False):
        self.binary = binary
        self.server = LocalAdbServer(binary)
        self.shared = SharedAdb() if prefer_existing else None
        self.routes = {}
        self.route_lock = threading.RLock()
    @staticmethod
    def validate_serial(serial):
        if serial and not re.fullmatch(r'[A-Za-z0-9._:\-]{1,160}', serial): raise ValueError('设备序列号格式无效')
    def command(self, serial, *args):
        if not self.binary: raise ValueError('未找到 ADB，请在连接设置中指定 adb.exe')
        self.validate_serial(serial)
        if self.routes.get(serial) == 'shared': raise ValueError('现有连接必须使用兼容协议，不能启动 ADB 客户端')
        command = [self.binary, '-H', '127.0.0.1', '-P', str(self.server.ensure())]
        if serial: command += ['-s', serial]
        return command + list(args)
    def spawn(self, serial, *args, **kwargs):
        self.validate_serial(serial)
        if self.routes.get(serial) == 'shared': return self.shared.spawn(serial, *args, **kwargs)
        return subprocess.Popen(self.command(serial, *args), stdin=subprocess.DEVNULL,
                                env=child_environment(), creationflags=CREATE_NO_WINDOW, **kwargs)
    def close(self): self.server.close()
    def run(self, serial, *args, timeout=25, binary=False):
        self.validate_serial(serial)
        if self.routes.get(serial) == 'shared': return self.shared.run(serial, *args, timeout=timeout, binary=binary)
        command = self.command(serial, *args)
        try:
            result = subprocess.run(command, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                                    env=child_environment(), creationflags=CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired as exc:
            raise ValueError('ADB 操作超时，请检查 USB 连接与手机授权后重试') from exc
        except OSError as exc:
            raise ValueError('无法启动 ADB，请检查连接设置中的路径与 ADB 依赖文件') from exc
        if result.returncode:
            detail = result.stderr.decode('utf-8',errors='replace').strip()[:600]
            if any(value in detail.lower() for value in ('cannot connect to daemon', 'failed to start daemon', "doesn't match this client")):
                raise ValueError('独立 ADB 连接失败，请刷新重试；若使用自定义 ADB，请将路径留空后保存')
            raise ValueError(detail or 'ADB 操作失败')
        return result.stdout if binary else result.stdout.decode('utf-8',errors='replace')
    def devices(self, refresh_routes=False):
        with self.route_lock:
            shared = []
            if self.shared:
                try: shared = self.parse_devices(self.shared.devices(), 'shared')
                except ValueError: pass  # No existing service is a normal startup state.
            private = []
            if self.binary and (not shared or self.server.process is not None or 'private' in self.routes.values()):
                private = self.parse_devices(self.run(None,'devices','-l'), 'private')
            rows = []
            available = {}
            for row in shared + private:
                available.setdefault(row['serial'], set()).add(row['connection'])
            for row in shared + private:
                # Only the idle UI refresh may change a route. Captures and
                # forward cleanup keep using the service they started with.
                if refresh_routes and self.routes.get(row['serial']) not in available[row['serial']]:
                    self.routes[row['serial']] = row['connection']
                route = self.routes.setdefault(row['serial'], row['connection'])
                if route == row['connection']: rows.append(row)
            return rows
    @staticmethod
    def parse_devices(text, connection):
        rows = []
        for line in text.splitlines():
            parts = line.split()
            if len(parts) < 2 or parts[1] not in ('device','offline','unauthorized','recovery','sideload','bootloader','no'): continue
            model = next((p[6:] for p in parts[2:] if p.startswith('model:')), '')
            rows.append({'serial':parts[0], 'state':parts[1], 'model':model.replace('_',' '), 'connection':connection})
        return rows
    def require(self, serial):
        device = next((d for d in self.devices() if d['serial'] == serial), None)
        if not device or device['state'] != 'device': raise ValueError('设备未连接或未授权，请在手机上确认 USB 调试')
        return device


class Engine:
    def __init__(self, root, adb=None):
        self.root = Path(root); self.root.mkdir(parents=True, exist_ok=True)
        self.jobs_dir = self.root / 'jobs'; self.jobs_dir.mkdir(exist_ok=True)
        settings = self.settings()
        self.adb = adb or Adb(settings.get('adbPath') or default_adb(), prefer_existing=not settings.get('adbPath'))
        self.lock = threading.RLock(); self.events = {}; self.threads = {}; self.capture = None; self.chats = None
        from device_sources import DeviceSources
        self.sources = DeviceSources(self)
        for file in self.jobs_dir.glob('*/job.json'):
            row = json.loads(file.read_text(encoding='utf-8'))
            if row.get('status') in ('queued','running','stopping'):
                known={a['path'] for a in row.get('artifacts',[])}
                for video in (file.parent/'originals').glob('recording-*.mp4'):
                    relative=video.relative_to(file.parent).as_posix()
                    if relative not in known and video.stat().st_size:
                        row.setdefault('artifacts',[]).append(self.artifact(file.parent.name,video,'recording',
                            source=row.get('device',{}).get('sourceType','scrcpy-h264'),computerRecorded=True,recovered=True,incomplete=True))
                row.update(status='interrupted',finishedAt=now(),message='上次程序中断；已有原始文件保留')
                atomic_json(file,row)
                atomic_json(file.parent/'manifest.json',{'format':'packagetrace.mobile.v1','job':row,'note':'中断后保留的视频片段可能不完整，请核对可播放范围。'})
    def settings(self):
        path = self.root / 'settings.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    def save_settings(self, path):
        if path and (not Path(path).is_file() or Path(path).name.lower() != 'adb.exe'): raise ValueError('请选择有效的 adb.exe')
        with self.lock:
            if self.chats and self.chats.active(): raise ValueError('请先结束聊天采集再修改 ADB')
            if any(not e.is_set() and self.threads[k].is_alive() for k,e in self.events.items()): raise ValueError('请等待当前采集结束后修改 ADB')
            atomic_json(self.root/'settings.json',{'adbPath':path})
            if isinstance(self.adb, Adb): self.adb.close()
            self.adb = Adb(path or default_adb(), prefer_existing=not path)
    def path(self, job_id):
        if not re.fullmatch('[0-9a-f]{32}',job_id): raise ValueError('任务标识无效')
        return self.jobs_dir / job_id
    def job(self, job_id):
        return json.loads((self.path(job_id)/'job.json').read_text(encoding='utf-8'))
    def jobs(self):
        with self.lock:
            return sorted([json.loads(p.read_text(encoding='utf-8')) for p in self.jobs_dir.glob('*/job.json')],key=lambda r:r['createdAt'],reverse=True)
    def update(self, job_id, **changes):
        with self.lock:
            row = self.job(job_id); row.update(changes); atomic_json(self.path(job_id)/'job.json',row)
            return row
    def log(self, job_id, message):
        with (self.path(job_id)/'activity.jsonl').open('a',encoding='utf-8') as output:
            output.write(json.dumps({'time':now(),'message':message},ensure_ascii=False)+'\n')
    def artifact(self, job_id, path, kind, **meta):
        return {'path':str(Path(path).relative_to(self.path(job_id))).replace('\\','/'), 'kind':kind,'size':Path(path).stat().st_size,'sha256':digest(path),'createdAt':now(),**meta}
    def start(self, options):
        serial = options.get('serial',''); device = self.sources.require(serial)
        kind = options.get('kind','screenshot')
        if kind not in ('screenshot','scroll','longshot','record','export_apps'): raise ValueError('不支持的采集类型')
        self.sources.capability(serial, 'apps' if kind=='export_apps' else 'autoScroll' if kind in ('scroll','longshot') else kind)
        if kind in ('scroll','longshot') and device.get('capabilities',{}).get('requiresScrollCheck'):
            raise ValueError('此通道请使用“聊天采集 → 试翻一页 → 自动翻页”，以保留试翻记录与连续录像')
        opts = dict(options)
        if kind != 'export_apps' and self.capture is None: raise ValueError('电脑画面采集服务尚未就绪')
        if options.get('quality',1280) not in (720,1280,1920): raise ValueError('请选择受支持的投屏清晰度')
        for key,default,low,high in [('count',20,1,300),('interval',1.2,.4,15),('duration',0,0,86400),('duplicateLimit',3,1,10),('cropTop',0,0,1500),('cropBottom',0,0,1500),('swipeRatio',.65,.1,.85),('segment',12,2,30)]:
            value = float(opts.get(key,default))
            if not low <= value <= high: raise ValueError(f'{key} 超出范围 {low}–{high}')
            opts[key] = value if key in ('interval','swipeRatio') else int(value)
        if opts.get('direction','up') not in ('up','down'): raise ValueError('滑动方向无效')
        if kind == 'export_apps':
            if not 1 <= len(opts.get('packages',[])) <= 200: raise ValueError('请选中 1–200 个应用')
            for name in opts['packages']: self.package(name)
        with self.lock:
            if self.chats and self.chats.active(): raise ValueError('聊天采集正在运行，请在聊天采集中保存页面或先结束会话')
            def conflicts(other):
                pair={kind,other['kind']}
                return not ('record' in pair and len(pair)==2 and pair <= {'record','screenshot','scroll','longshot'})
            if any(r['serial']==serial and r['status'] in ('queued','running','stopping') and conflicts(r) for r in self.jobs()): raise ValueError('该设备已有同类任务在运行，请先停止或等待完成')
            job_id = uuid.uuid4().hex; folder = self.path(job_id); (folder/'originals').mkdir(parents=True); (folder/'derived').mkdir()
            row = {'id':job_id,'serial':serial,'device':device,'kind':kind,'status':'queued','createdAt':now(),'options':opts,'artifacts':[],'count':0,'message':'准备采集'}
            atomic_json(folder/'job.json',row); self.events[job_id] = threading.Event()
            thread = threading.Thread(target=self._run,args=(job_id,),daemon=True); self.threads[job_id]=thread; thread.start()
            return row
    def stop(self, job_id):
        with self.lock:
            row = self.job(job_id)
            if row['status'] in ('queued','running','stopping') and job_id in self.events:
                self.events[job_id].set(); return self.update(job_id,status='stopping',message='正在停止并保存已采集文件…')
            return row
    def _run(self, job_id):
        row = self.update(job_id,status='running',message='采集中'); artifacts=[]
        try:
            if row['kind']=='record': self._record(row,artifacts)
            elif row['kind']=='export_apps': self._export_apps(row,artifacts)
            else:
                with self.capture.acquire(row['serial'], row['options'].get('quality',1280)) as session:
                    self._capture(row,artifacts,session)
            self.update(job_id,status='cancelled' if self.events[job_id].is_set() and row['kind']!='record' else 'done',message=('电脑录屏已结束并保存' if artifacts else '录制已结束，未收到可保存的视频帧') if row['kind']=='record' else ('已停止并保存部分结果' if self.events[job_id].is_set() else '采集完成'))
        except Exception as error:
            self.log(job_id,str(error)); self.update(job_id,status='error',message=str(error)[:800])
        finally:
            self.update(job_id,finishedAt=now(),artifacts=artifacts)
            self.log(job_id,'任务结束，原始文件与派生文件分开保存')
            saved = self.job(job_id)
            atomic_json(self.path(job_id)/'manifest.json',{'format':'packagetrace.mobile.v1','job':saved,'note':'SHA-256 用于核对文件一致性；长图为派生结果，须核对接缝。'})
    def _capture(self,row,artifacts,session):
        job_id=row['id']; serial=row['serial']; opts=row['options']; previous=None; repeated=0; batch=[]; part=1
        count=1 if row['kind']=='screenshot' else opts['count']
        def flush():
            nonlocal batch,part
            if batch:
                path=self.path(job_id)/'derived'/f'longshot-{part:03}.png'
                joins=stitch(batch,path); artifacts.append(self.artifact(job_id,path,'longshot',joins=joins)); batch=[]; part+=1
        for index in range(count):
            if self.events[job_id].is_set(): break
            raw,image,frame_meta=session.video_frames.snapshot(self.events[job_id])
            if opts['cropTop']+opts['cropBottom'] >= image.height-100: raise ValueError('裁剪高度过大，至少保留 100 像素')
            cropped=image.crop((0,opts['cropTop'],image.width,image.height-opts['cropBottom']))
            duplicate=previous is not None and similarity(previous,cropped)>=.995
            if duplicate:
                repeated+=1; self.log(job_id,f'检测到重复屏幕 {repeated}/{opts["duplicateLimit"]}')
            else:
                repeated=0; path=self.path(job_id)/'originals'/f'screen-{index+1:04}.png'; path.write_bytes(raw)
                artifacts.append(self.artifact(job_id,path,'screenshot',**frame_meta))
                if row['kind']=='longshot':
                    batch.append(cropped)
                    if len(batch)>=opts['segment']: flush()
                self.update(job_id,count=sum(a['kind']=='screenshot' for a in artifacts),artifacts=list(artifacts),message=f'已检查 {index+1} 屏')
            previous=cropped
            if repeated>=opts['duplicateLimit']: self.log(job_id,'重复屏幕达到阈值，停止滚动'); break
            if index+1<count and not self.events[job_id].is_set():
                self.capture.swipe(session,image,opts,self.events[job_id])
                if self.events[job_id].wait(opts['interval']): break
        if row['kind']=='longshot': flush()
    def _record(self,row,artifacts):
        job_id=row['id']; stop=self.events[job_id]; duration=row['options']['duration']; started=time.monotonic()
        def finished(path,meta):
            artifacts.append(self.artifact(job_id,path,'recording',**meta))
            self.update(job_id,artifacts=list(artifacts),count=len(artifacts))
            self.log(job_id,f'电脑保存视频片段 {path.name}')
        writer=Mp4Recorder(self.path(job_id)/'originals',finished)
        self.log(job_id,'由电脑保存所选画面来源；开始时保留最近关键帧组，不在手机生成录屏文件')
        last_state=''; last_progress=0
        def waiting(message):
            nonlocal last_state
            if message!=last_state: self.log(job_id,message);last_state=message
            self.update(job_id,message=message,recordingState='waiting',elapsedSeconds=int(time.monotonic()-started))
        def ended(): return stop.is_set() or (duration>0 and time.monotonic()-started>=duration)
        try:
            while not ended():
                lease=self.capture.acquire(row['serial'],row['options'].get('quality',1280))
                try: session=lease.__enter__()
                except ValueError as error:
                    waiting('等待手机画面恢复 · '+str(error)[:160]);stop.wait(2);continue
                subscription=session.video_frames.subscribe()
                writer.provenance=getattr(session,'provenance',None)
                try:
                    while not ended():
                        try: packet=subscription.get(.25)
                        except queue.Empty: packet=b''
                        if packet is None: break
                        if packet: writer.feed(packet)
                        if time.monotonic()-last_progress>=1:
                            elapsed=int(time.monotonic()-started)
                            state='recording' if writer.frames else 'waiting'
                            message=f'电脑录制中 · {elapsed} 秒 · {writer.total_frames} 帧' if writer.frames else '等待手机视频关键帧 · 可随时结束录制'
                            self.update(job_id,message=message,recordingState=state,elapsedSeconds=elapsed)
                            last_progress=time.monotonic();last_state=''
                finally:
                    session.video_frames.unsubscribe(subscription)
                    try: writer.close()
                    finally: lease.__exit__(None,None,None)
                if not ended():
                    waiting('手机画面中断 · 已保存现有片段，等待重新连接；可随时结束录制')
                    stop.wait(2)
        finally: writer.close()
    @staticmethod
    def package(name):
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+',name): raise ValueError('应用包名格式无效')
        return name
    def apps(self,serial,system=False):
        self.sources.capability(serial,'apps')
        args=['shell','pm','list','packages'] + ([] if system else ['-3'])
        return [{'package':line[8:].strip()} for line in self.adb.run(serial,*args,timeout=45).splitlines() if line.startswith('package:')]
    def _export_apps(self,row,artifacts):
        for package in row['options']['packages']:
            if self.events[row['id']].is_set(): break
            paths=[s[8:].strip() for s in self.adb.run(row['serial'],'shell','pm','path',package).splitlines() if s.startswith('package:')]
            if not paths: raise ValueError(f'应用已不存在或无法读取：{package}')
            folder=self.path(row['id'])/'originals'/package; folder.mkdir()
            for index,remote in enumerate(paths):
                if not re.fullmatch(r'/[A-Za-z0-9_./=@+:~\-]+\.apk',remote): raise ValueError('设备返回的 APK 路径不符合预期')
                path=folder/f'{index:02}-{Path(remote).name}'
                self.adb.run(row['serial'],'pull',remote,str(path),timeout=180)
                if not zipfile.is_zipfile(path): raise ValueError('导出的 APK 不是有效 ZIP 容器')
                artifacts.append(self.artifact(row['id'],path,'apk',package=package,devicePath=remote))
            self.update(row['id'],count=len(artifacts),artifacts=list(artifacts),message=f'已导出 {package}（含拆分包）')
    def uninstall(self,serial,package,confirmation):
        self.sources.capability(serial,'apps')
        self.package(package)
        if confirmation!=package: raise ValueError('请输入完整包名确认卸载')
        if self.chats and self.chats.active(): raise ValueError('聊天采集期间不能卸载应用')
        self.adb.require(serial)
        if any(r['serial']==serial and r['status'] in ('queued','running','stopping') for r in self.jobs()): raise ValueError('采集期间不能卸载应用')
        result=self.adb.run(serial,'uninstall',package,timeout=90)
        if 'Success' not in result: raise ValueError(result.strip() or '卸载未成功')
        with (self.root/'device-actions.jsonl').open('a',encoding='utf-8') as log:
            log.write(json.dumps({'time':now(),'serial':serial,'action':'uninstall','package':package})+'\n')
        return {'message':'已卸载 '+package}
    def export(self,job_id):
        if self.job(job_id)['status'] in ('queued','running','stopping'): raise ValueError('请先停止或等待采集完成再导出')
        path=self.root/'exports'; path.mkdir(exist_ok=True); output=path/f'{job_id}-{uuid.uuid4().hex[:8]}.zip'
        with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
            for file in self.path(job_id).rglob('*'):
                if file.is_file(): archive.write(file,str(file.relative_to(self.path(job_id))))
        return output
    def shutdown(self):
        for event in self.events.values(): event.set()
        deadline=time.monotonic()+12
        for thread in list(self.threads.values()): thread.join(max(0,deadline-time.monotonic()))
