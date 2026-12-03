"""Conversation capture: immutable full frames, source video and explicit review gaps."""
import html
import json
from pathlib import Path
import queue
import re
import shutil
import threading
import time
import uuid
import zipfile
from mobile import atomic_json, digest, now, similarity
from video_capture import Mp4Recorder
from chat_progress import chat_changed, observe_scroll

ACTIVE = ('starting', 'recording', 'waiting', 'stopping')


class ChatSessions:
    def __init__(self, engine):
        self.engine = engine; self.lock = engine.lock; self.runs = {}
        self.root = engine.root / 'chat-sessions'; self.root.mkdir(exist_ok=True)
        engine.chats = self
        for file in self.root.glob('*/session.json'):
            row = json.loads(file.read_text(encoding='utf-8'))
            if row['state'] in ACTIVE:
                known = {item['path'] for item in row['segments'] + row['pages']}
                for path in (file.parent/'originals').glob('*'):
                    if path.name.endswith(('.mp4', '.png')) and path.relative_to(file.parent).as_posix() not in known:
                        item = self.artifact(file.parent.name, path)
                        item.update(incomplete=True, recovered=True)
                        if path.suffix == '.mp4': row['segments'].append(item)
                        else:
                            item.update(number=len(row['pages'])+1, issues=['程序中断，页面来源定位未完成'])
                            row['pages'].append(item)
                row.update(state='interrupted', auto=False, turnBusy=False, endedAt=now(), message='上次程序中断；已有文件保留，请核对可播放范围')
                row['events'].append({'time':now(),'type':'gap','message':row['message']})
                atomic_json(file, row)
                self.seal(row['id'])

    def path(self, key):
        if not re.fullmatch(r'[a-f0-9]{32}', key): raise ValueError('会话标识无效')
        return self.root/key

    def get(self, key):
        with self.lock: return json.loads((self.path(key)/'session.json').read_text(encoding='utf-8'))

    def edit(self, key, change):
        with self.lock:
            row = self.get(key); change(row); row['updatedAt'] = now()
            atomic_json(self.path(key)/'session.json', row); return row

    def update(self, key, **values): return self.edit(key, lambda row: row.update(values))

    def event(self, key, kind, message):
        return self.edit(key, lambda row: row['events'].append({'time':now(),'type':kind,'message':message}))

    def listing(self):
        with self.lock:
            rows = [json.loads(p.read_text(encoding='utf-8')) for p in self.root.glob('*/session.json')]
            return sorted([{**{k:v for k,v in r.items() if k not in ('pages','segments','marks','events')},
                            'pageCount':len(r['pages']), 'markCount':len(r['marks']),
                            'reviewCount':sum(bool(p.get('issues')) and not p.get('review') for p in r['pages']) + sum(e['type']=='gap' for e in r['events'])}
                           for r in rows], key=lambda r:r['createdAt'], reverse=True)

    def delete(self, key, confirmation):
        with self.lock:
            folder = self.path(key)
            root = self.root.resolve()
            # Only an immediate, real session folder may be removed. Never follow links.
            if folder.is_symlink() or folder.is_junction() or folder.resolve().parent != root:
                raise ValueError('会话存储路径异常，未删除任何文件')
            if confirmation != key:
                raise ValueError('请先确认删除这条会话及其截图、录像')
            row = self.get(key)
            run = self.runs.get(key)
            if row['state'] in ACTIVE or (run and run['thread'].is_alive()):
                raise ValueError('会话仍在采集或保存，请先结束后再删除')
            pending = [folder]
            while pending:
                for child in pending.pop().iterdir():
                    if child.is_symlink() or child.is_junction():
                        raise ValueError('会话中存在链接目录或文件，未删除任何文件')
                    if child.is_dir(): pending.append(child)
            try:
                # Retain the list entry until data removal succeeds, so a locked file can be retried.
                for child in folder.iterdir():
                    if child.name in ('session.json', 'manifest.json'): continue
                    if child.is_dir(): shutil.rmtree(child)
                    else: child.unlink()
                (folder/'manifest.json').unlink(missing_ok=True)
                (folder/'session.json').unlink()
                folder.rmdir()
            except OSError as exc:
                if folder.is_dir() and not (folder/'session.json').exists(): atomic_json(folder/'session.json',row)
                raise ValueError('删除未完成，部分文件可能已删除。请关闭占用此会话文件的播放器或程序，再重试删除。') from exc
            self.runs.pop(key,None)
            return {'deleted':True,'id':key}

    def active(self, serial=None):
        with self.lock:
            return any(run['thread'].is_alive() and (not serial or run['serial']==serial) for run in self.runs.values())

    def blocked(self, serial):
        with self.lock:
            return any(run['serial']==serial and run['thread'].is_alive() and
                       (self.get(key)['auto'] or self.get(key)['turnBusy']) for key,run in self.runs.items())

    @staticmethod
    def text(value, limit=160):
        if not isinstance(value, str) or len(value)>limit: raise ValueError('填写内容过长或格式无效')
        return value.strip()

    def start(self, options):
        serial = options.get('serial',''); device = self.engine.sources.capability(serial,'chat')
        quality = options.get('quality',1920)
        if quality not in (720,1280,1920): raise ValueError('清晰度无效')
        fields = {k:self.text(options.get(k,'')) for k in ('caseName','appName','title','peer')}
        fields['title'] = fields['title'] or '未命名聊天'
        with self.lock:
            if self.active() or any(r['status'] in ('queued','running','stopping') for r in self.engine.jobs()):
                raise ValueError('请先结束当前采集，再开始聊天会话')
            key = uuid.uuid4().hex; (self.path(key)/'originals').mkdir(parents=True)
            row = dict(id=key, format='packagetrace.chat.v1', **fields, metadataSource='operator', serial=serial, device=device,
                       quality=quality, state='starting', createdAt=now(), updatedAt=now(), auto=False, turnBusy=False,
                       message='正在启动电脑录像…', pages=[], segments=[], marks=[], events=[], options={}, scrollCheck=None, scrollStatus=None)
            atomic_json(self.path(key)/'session.json',row)
            run = dict(serial=serial, stop=threading.Event(), turnStop=threading.Event(), commands=queue.Queue(30), source=None)
            thread = threading.Thread(target=self._run,args=(key,run),daemon=True); run['thread']=thread
            self.runs[key]=run; thread.start(); return row

    def command(self, key, payload):
        action=payload.get('action'); run=self.runs.get(key)
        with self.lock:
            row=self.get(key)
            if action=='metadata':
                fields={k:self.text(payload.get(k,row[k])) for k in ('caseName','appName','title','peer')}
                if not fields['title']: raise ValueError('请填写会话标题')
                self.event(key,'metadata','操作者修订会话信息；先前值：'+json.dumps({k:row[k] for k in fields},ensure_ascii=False))
                result=self.update(key,**fields)
                if row['state'] not in ACTIVE: self.seal(key)
                return result
            if action=='review':
                number=payload.get('page');note=self.text(payload.get('note','已人工核对'),1000)
                if type(number)!=int or not 1<=number<=len(row['pages']): raise ValueError('页面不存在')
                self.event(key,'review',f'人工核对第 {number} 页：{note}')
                result=self.edit(key,lambda r:r['pages'][number-1].update(review={'time':now(),'note':note}))
                if row['state'] not in ACTIVE:self.seal(key)
                return result
            if not run or not run['thread'].is_alive() or row['state']=='stopping': raise ValueError('会话已结束或正在保存')
            if action=='stop':
                run['stop'].set(); run['turnStop'].set()
                return self.update(key,state='stopping',auto=False,message='正在保存末页与录像…')
            if action=='pause':
                run['turnStop'].set(); self.event(key,'pause','暂停自动翻页，录像继续')
                return self.update(key,auto=False,scrollStatus={'status':'paused','time':now(),'reason':'操作者暂停，未判断边界'},message='自动翻页已暂停 · 录像继续')
            if row['state']!='recording': raise ValueError('等待录像收到画面后再操作')
            if action in ('auto','test-scroll'):
                self.engine.sources.capability(run['serial'],'autoScroll')
                direction=payload.get('direction','down'); speed=payload.get('speed','normal')
                if direction not in ('up','down') or speed not in ('normal','slow'): raise ValueError('翻页选项无效')
                mode=payload.get('mode','fixed')
                if mode not in ('fixed','boundary'): raise ValueError('请选择按次数采集或自动检查边界')
                limit=payload.get('limit',100)
                if type(limit)!=int or not 1<=limit<=1000: raise ValueError('采集上限为 1–1000 页')
                top,bottom=payload.get('top',15),payload.get('bottom',85)
                if any(type(n) not in (int,float) for n in (top,bottom)) or not (5<=top<bottom<=95 and bottom-top>=30): raise ValueError('聊天区域应在 5%–95% 之间，高度至少 30%')
                if row['turnBusy']: raise ValueError('正在完成当前页，请稍后开始')
                if row['auto']: raise ValueError('请先暂停当前翻页，再修改选项')
                if run['source'] and run['source'].read_only: raise ValueError('请先开启允许电脑操作')
                check_key={'direction':direction,'top':top,'bottom':bottom}
                if action=='auto' and row['device'].get('capabilities',{}).get('requiresScrollCheck') and row.get('scrollCheck')!=check_key:
                    raise ValueError('请先在当前聊天区域“试翻一页”，确认控制生效后再自动翻页')
                run['turnStop'].clear()
                self.event(key,'control-test' if action=='test-scroll' else 'auto','试翻一页并检查聊天区域变化' if action=='test-scroll' else f'开始自动翻页：{"自动检查边界" if mode=="boundary" else "按次数采集"}；方向 {"更早消息" if direction=="down" else "更新消息"}；安全上限 {limit} 次')
                return self.update(key,auto=True, options={'direction':direction,'mode':mode,'interval':2 if speed=='normal' else 3.5,'swipeRatio':.45,'limit':1 if action=='test-scroll' else limit,'regionTop':top/100,'regionBottom':bottom/100,'trial':action=='test-scroll','checkKey':check_key}, autoCount=0,
                                   scrollStatus={'status':'observing','direction':direction,'progressTurns':0,'stationaryChecks':0,'time':now(),'reason':'开始观察本轮聊天内容移动，尚未判断边界'})
            if action not in ('page','mark'): raise ValueError('操作无效')
            if row['auto'] or row['turnBusy']: raise ValueError('请先暂停自动翻页，再保存或标记当前页')
            label=self.text(payload.get('label','重点'),80)
            note=self.text(payload.get('note',''),1000)
            try: run['commands'].put_nowait({'action':action,'label':label,'note':note,'requestedAt':now()})
            except queue.Full: raise ValueError('正在保存，请稍后再试')
            return row

    def artifact(self, key, path):
        return {'path':path.relative_to(self.path(key)).as_posix(),'size':path.stat().st_size,'sha256':digest(path),'createdAt':now()}

    def _page(self, key, run, source, generation, reason, command=None, stable=False):
        raw,image,meta=source.video_frames.snapshot(run['stop'], timeout=2)
        issues=[]
        if stable:
            settled=False
            for _ in range(6):
                if run['turnStop'].wait(.25): break
                next_raw,next_image,next_meta=source.video_frames.snapshot(run['stop'],timeout=2)
                settled=image.size==next_image.size and not chat_changed(image,next_image,self.get(key)['options'])
                raw,image,meta=next_raw,next_image,next_meta
                if settled: break
            if not settled: issues.append('翻页后画面仍在变化，请核对加载与衔接')
        previous=run.get('image'); duplicate=previous is not None and similarity(previous,image)>=.995
        if reason=='auto':
            if previous is not None:
                duplicate=previous.size==image.size and not chat_changed(previous,image,self.get(key)['options'])
            if duplicate: issues.append('疑似重复或历史未加载；已保留此页')
            else: issues.append('自动翻页衔接待人工核对')
        if previous is not None and previous.size!=image.size: issues.append('画面方向或分辨率变化')
        with self.lock:
            row=self.get(key); number=len(row['pages'])+1
            if number>3000: raise ValueError('单次会话已到 3000 页上限，请结束后新建批次')
            path=self.path(key)/'originals'/f'page-{number:05}.png'; path.write_bytes(raw)
            item=dict(self.artifact(key,path), **meta, number=number, generation=generation, reason=reason, settled=(settled if stable else None),
                      issues=issues, duplicateOf=(number-1 if duplicate else None))
            row['pages'].append(item)
            if command and command['action']=='mark':
                row['marks'].append({'id':uuid.uuid4().hex,'page':number,'label':command['label'],'note':command['note'],
                                     'requestedAt':command['requestedAt'],'createdAt':now()})
            row['message']=f'已保存 {number} 页 · 录像继续'; row['updatedAt']=now()
            atomic_json(self.path(key)/'session.json',row)
        run['image']=image; return image,duplicate

    def _assess(self,key,run,status,reason,**extra):
        """Persist each observation with its saved page references for later review."""
        with self.lock:
            if run['turnStop'].is_set() or run['stop'].is_set(): return
            row=self.get(key)
            value={**(row.get('scrollStatus') or {}),**extra,'status':status,'reason':reason,'time':now(),'turn':row.get('autoCount',0)}
            self.update(key,scrollStatus=value,message=reason+' · 录像继续')
            self.event(key,'scroll-observation',f'第 {value["turn"]} 次翻页 · {reason}'+(' · 对照页 '+', '.join(str(n) for n in extra['pages']) if extra.get('pages') else ''))
            return True

    def _evaluate_turn(self,key,run,source,generation,before,after,options):
        if run['turnStop'].is_set() or run['stop'].is_set(): return
        row=self.get(key); pages=[row['pages'][-2]['number'],row['pages'][-1]['number']]
        observed=observe_scroll(before,after,options)
        # An unmatched frame may be a transition or delayed load. Recheck the
        # same gesture before pausing; never send a blind additional swipe.
        if observed in ('stationary','changed') and options.get('mode')=='boundary' and row['pages'][-1].get('settled'):
            reason='画面暂未移动，等待加载后复查' if observed=='stationary' else '暂未确认内容位移，等待画面更新后复查'
            self._assess(key,run,'checking',reason,pages=pages)
            if run['turnStop'].wait(options['interval']) or run['stop'].is_set(): return
            after,_=self._page(key,run,source,generation,'boundary-check',stable=True)
            pages.append(self.get(key)['pages'][-1]['number'])
            observed=observe_scroll(before,after,options)
        if run['turnStop'].is_set() or run['stop'].is_set(): return
        row=self.get(key); progress=(row.get('scrollStatus') or {}).get('progressTurns',0)
        checks=(row.get('scrollStatus') or {}).get('stationaryChecks',0)
        if not row['pages'][-1].get('settled'):
            status,reason='indeterminate','画面仍在变化，无法判断加载是否完成；已暂停翻页'
        elif observed=='geometry-changed':
            status,reason='indeterminate','画面方向或尺寸变化，无法判断边界；请重新核对区域'
        elif observed=='moved':
            self._assess(key,run,'moving','检测到聊天内容沿所选方向移动，尚未出现边界迹象',progressTurns=progress+1,stationaryChecks=0,pages=pages)
            return
        elif observed=='stationary' and options.get('mode')=='boundary' and progress:
            checks+=1
            if checks<3:
                self._assess(key,run,'checking',f'连续 {checks}/3 次翻页未见内容移动，继续检查边界',stationaryChecks=checks,pages=pages)
                return
            target='顶部（更早消息方向）' if options['direction']=='down' else '底部（更新消息方向）'
            status,reason='suspected-boundary',f'疑似到达{target}：连续 3 次翻页并等待后仍无移动；已暂停，请核对首尾内容'
        elif observed=='stationary':
            status,reason='indeterminate','未观察到内容移动，可能已到边界、加载失败或控制未生效；已暂停翻页'
        elif observed=='opposite':
            status,reason='indeterminate','检测到与所选方向相反的移动；请检查翻页方向，已暂停'
        elif options.get('mode')!='boundary':
            self._assess(key,run,'changed','聊天区域有变化，尚未确认内容移动或边界',stationaryChecks=0,pages=pages)
            return
        else:
            status,reason='indeterminate','等待复查后仍未确认内容位移；请核对当前页面和翻页区域，再试翻一页。未判定到顶或到底'
        with self.lock:
            if self._assess(key,run,status,reason,stationaryChecks=checks,pages=pages):
                self.update(key,auto=False)
                self.event(key,'gap',reason+'；未认定取得全部聊天记录')

    def _run(self, key, run):
        generation=''; fatal=None; connected=False
        def finished(path,meta):
            self.edit(key,lambda row:row['segments'].append(dict(self.artifact(key,path),**meta,generation=generation)))
        writer=Mp4Recorder(self.path(key)/'originals',finished)
        try:
            while not run['stop'].is_set():
                lease=self.engine.capture.acquire(run['serial'],self.get(key)['quality'])
                try: source=lease.__enter__()
                except ValueError as exc:
                    self.update(key,state='waiting',auto=False,message='等待设备 · '+str(exc)[:200]);run['stop'].wait(1);continue
                run['source']=source; generation=uuid.uuid4().hex; run['image']=None
                writer.provenance=getattr(source,'provenance',None)
                subscriber=source.video_frames.subscribe(); ready=threading.Event(); ended=threading.Event(); errors=[]
                def record():
                    try:
                        while True:
                            try: packet=subscriber.get(.2)
                            except queue.Empty: continue
                            if packet is None: break
                            writer.feed(packet)
                            if writer.frames: ready.set()
                    except Exception as exc: errors.append(exc)
                    finally:
                        try: writer.close()
                        except Exception as exc: errors.append(exc)
                        ended.set()
                recording=threading.Thread(target=record,daemon=True);recording.start()
                try:
                    deadline=time.monotonic()+15
                    while not ready.wait(.05) and not ended.is_set() and not run['stop'].is_set():
                        if time.monotonic()>deadline: raise ValueError('等待首帧超时，请检查手机是否能正常投屏')
                    if errors: raise errors[0]
                    if run['stop'].is_set(): break
                    if not ready.is_set(): raise ValueError('视频连接在首帧前中断')
                    self.update(key,state='recording',auto=False,scrollCheck=None,scrollStatus=None,actualQuality=getattr(source,'quality',None),message='电脑录像已开始 · 可以保存页面')
                    self.event(key,'resume' if connected else 'start','画面已恢复，请核对会话位置再开启自动翻页' if connected else '收到录像首帧，开始聊天采集')
                    self._page(key,run,source,generation,'resume' if connected else 'start');connected=True
                    while not run['stop'].is_set() and not ended.is_set():
                        try: command=run['commands'].get(timeout=.1)
                        except queue.Empty: command=None
                        if command: self._page(key,run,source,generation,command['action'],command)
                        row=self.get(key)
                        if row['auto']:
                            self.update(key,turnBusy=True)
                            try:
                                if source.read_only:
                                    self._assess(key,run,'indeterminate','控制已切换只读，无法继续检查边界')
                                    self.update(key,auto=False,message='已切换只读 · 自动翻页暂停，录像继续');continue
                                if row.get('autoCount',0)>=row['options']['limit']:
                                    self._assess(key,run,'limit','已到本轮安全上限，尚未确认边界；可核对后继续一轮')
                                    self.update(key,auto=False);continue
                                before=run['image']
                                # Save the current page before the first gesture, even if the
                                # operator navigated since starting the recording.
                                if row.get('autoCount',0)==0:
                                    before,_=self._page(key,run,source,generation,'before-scroll')
                                self.engine.capture.swipe(source,before,row['options'],run['turnStop'])
                                run['turnStop'].wait(row['options']['interval'])
                                if run['stop'].is_set(): break
                                after,duplicate=self._page(key,run,source,generation,'auto',stable=True)
                                self.edit(key,lambda r:r.update(autoCount=r.get('autoCount',0)+1))
                                unchanged=not chat_changed(before,after,row['options'])
                                if row['options'].get('trial'):
                                    stable=self.get(key)['pages'][-1]['issues'][0:1]!=['翻页后画面仍在变化，请核对加载与衔接']
                                    passed=not unchanged and stable and not run['turnStop'].is_set()
                                    self.update(key,auto=False,scrollCheck=row['options']['checkKey'] if passed else None,
                                                message='试翻页后聊天区域已变化 · 请核对方向与衔接，再开始自动翻页' if passed else '试翻未确认有效变化 · 请核对控制设备、当前页面和聊天区域，录像继续')
                                    self.event(key,'control-test','试翻页检测到区域变化；不等同于证明设备绑定或聊天完整' if passed else '试翻页未通过；未开启连续翻页')
                                    self._assess(key,run,'trial' if passed else 'indeterminate','试翻已检测到变化，请核对方向与衔接；尚未判断边界' if passed else '试翻未确认有效变化，请核对控制设备与聊天区域；无法判断边界')
                                    continue
                                self._evaluate_turn(key,run,source,generation,before,after,row['options'])
                            except ValueError as exc:
                                self._assess(key,run,'indeterminate','控制或画面异常，无法判断边界；'+str(exc)[:180])
                                self.update(key,auto=False,scrollCheck=None,message='翻页控制已暂停 · '+str(exc)[:180]+' · 录像继续')
                                self.event(key,'control-error','控制失败或采集未稳定：'+str(exc)[:240])
                            finally: self.update(key,turnBusy=False)
                    if errors: raise errors[0]
                    if run['stop'].is_set() and not ended.is_set():
                        try: self._page(key,run,source,generation,'end')
                        except Exception as exc: self.event(key,'gap','末页未保存：'+str(exc)[:200])
                except (ValueError, InterruptedError) as exc:
                    if errors: raise errors[0]
                    self.event(key,'gap',str(exc)[:300])
                finally:
                    source.video_frames.unsubscribe(subscriber); recording.join(5)
                    if recording.is_alive(): raise RuntimeError('录像保存未完成，请保留此会话目录')
                    lease.__exit__(None,None,None);run['source']=None
                if errors: raise errors[0]
                if not run['stop'].is_set():
                    self.update(key,state='waiting',auto=False,turnBusy=False,scrollStatus={'status':'indeterminate','time':now(),'reason':'连接中断，无法判断边界'},message='连接中断 · 保留已有文件，等待恢复')
                    self.event(key,'gap','视频连接中断；中断区间没有新画面，自动翻页已暂停。'+getattr(source,'message',''))
                    pending=0
                    while True:
                        try: run['commands'].get_nowait();pending+=1
                        except queue.Empty: break
                    if pending:self.event(key,'gap',f'中断前 {pending} 个保存或标记请求未完成，请恢复后重新保存')
                    run['stop'].wait(1)
        except Exception as exc:
            fatal=str(exc)[:500];self.event(key,'gap',fatal)
        finally:
            if not run['commands'].empty(): self.event(key,'gap',f'结束时有 {run["commands"].qsize()} 个保存或标记请求未完成')
            self.update(key,state='error' if fatal else 'ended',auto=False,turnBusy=False,endedAt=now(),
                        message=fatal or '采集已结束 · 请核对范围、衔接和缺口')
            self.seal(key)

    def linked(self, key):
        row=self.get(key)
        for page in row['pages']:
            pts=page.get('framePtsUs')
            if pts is None: continue
            matches=[s for s in row['segments'] if s.get('generation')==page.get('generation') and
                     s.get('firstPtsUs',float('inf'))<=pts<=s.get('lastPtsUs',-1) and not s.get('incomplete')]
            if matches:
                segment=matches[-1];page['video']={'path':segment['path'],'seconds':max(0,(pts-segment['firstPtsUs'])/1000000)}
        return row

    def seal(self,key):
        row=self.linked(key)
        atomic_json(self.path(key)/'manifest.json',{'format':'packagetrace.chat.v1','session':row,
                    'note':'范围为操作者实际浏览和保存的内容；整屏 PNG 来自压缩投屏视频。哈希只用于文件一致性核对。'})

    def export(self,key):
        with self.lock:
            row=self.linked(key)
            if row['state'] in ACTIVE or (key in self.runs and self.runs[key]['thread'].is_alive()): raise ValueError('请先结束会话再导出')
            self.seal(key)
            folder=self.path(key); output=self.engine.root/'exports';output.mkdir(exist_ok=True)
            target=output/f'chat-{key[:8]}-{uuid.uuid4().hex[:8]}.zip'
            report=self.report(row)
            with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
                for path in folder.rglob('*'):
                    if path.is_file(): z.write(path,path.relative_to(folder).as_posix())
                z.writestr('index.html',report)
                checks={p.relative_to(folder).as_posix():digest(p) for p in folder.rglob('*') if p.is_file()}
                import hashlib
                checks['index.html']=hashlib.sha256(report.encode('utf-8')).hexdigest()
                z.writestr('checksums.json',json.dumps(checks,ensure_ascii=False,indent=2))
            return target

    @staticmethod
    def report(row):
        esc=lambda v:html.escape(str(v),quote=True)
        out=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src \'self\'; media-src \'self\'; style-src \'unsafe-inline\'; base-uri \'none\'">',
             '<title>聊天采集阅读包</title><style>body{font:16px system-ui;color:#263550;background:#f5f6fb;max-width:1000px;margin:30px auto;padding:20px}section{background:white;border:1px solid #ddd;padding:20px;margin:20px 0;break-before:page}img{display:block;max-width:100%;max-height:85vh;margin:15px auto}video{display:block;width:auto;height:auto;max-width:100%;max-height:65vh;object-fit:contain;background:transparent}a{color:#6553ad}p{white-space:pre-wrap;overflow-wrap:anywhere}small{color:#666}@media print{video{display:none}img{max-height:23cm}section{break-inside:avoid}}</style>',
             f'<h1>{esc(row["title"])}</h1><p>{esc(row["caseName"])} · {esc(row["appName"])} · {esc(row["peer"])}</p>',
             f'<p>设备：{esc(row["serial"])} · 采集开始（UTC）：{esc(row["createdAt"])}</p>',
             '<p>会话信息由操作者填写。以下为独立整屏采集页；未拼接。采集时间不是消息发送时间，采集结束不代表完整聊天已取得。截图来自投屏视频，当前录像不含音频。</p>', '<h2>重点与上下文</h2>']
        provenance=row.get('device',{}).get('provenance')
        if provenance:
            out.append('<h2>画面来源</h2><p>电脑投屏窗口采集；设备身份由操作者填写，未经自动验证。外部画面由电脑重新编码；选区为操作者确认的手机整屏，未做尺寸拉伸。</p>')
            out.append('<p>'+esc(json.dumps(provenance,ensure_ascii=False,indent=2))+'</p>')
        if row.get('scrollStatus'):
            out.append('<h2>最后一次翻页观察</h2><p>'+esc(row['scrollStatus'].get('reason','尚未判断边界'))+'</p><p>边界提示来自所选画面区域对比，不是 App 历史消息总量或完整性证明。判断经过、方向和对照页见以下过程记录。</p>')
        for mark in row['marks']:
            out.append(f'<p><a href="#page-{int(mark["page"])}">第 {int(mark["page"])} 页 · {esc(mark["label"])}</a> {esc(mark["note"])}</p>')
        for event in row['events']:
            out.append(f'<p><small>{esc(event["time"])} · {esc(event["type"])}</small> {esc(event["message"])}</p>')
        for page in row['pages']:
            out.append(f'<section id="page-{int(page["number"])}"><h2>第 {int(page["number"])} 页</h2><small>采集时间（UTC）：{esc(page["createdAt"])}</small><p>{esc("；".join(page.get("issues",[])))}</p><img loading="lazy" src="{esc(page["path"])}" alt="完整采集页">')
            if page.get('video'): out.append(f'<a href="{esc(page["video"]["path"])}#t={page["video"]["seconds"]:.3f}">打开关联录像（{page["video"]["seconds"]:.3f} 秒）</a>')
            else: out.append('<p>录像定位不可用，请核对保留片段。</p>')
            if page.get('review'): out.append(f'<p>人工核对：{esc(page["review"]["note"])}</p>')
            out.append('</section>')
        out.append('<h2>录像片段</h2>')
        for segment in row['segments']:
            out.append(f'<p>{esc(segment["path"])} {"中断恢复文件，需核对" if segment.get("incomplete") else ""}</p><video controls preload="metadata" src="{esc(segment["path"])}"></video>')
        return ''.join(out)+'</html>'

    def shutdown(self):
        for run in self.runs.values(): run['stop'].set();run['turnStop'].set()
        deadline=time.monotonic()+9
        for run in self.runs.values(): run['thread'].join(max(0,deadline-time.monotonic()))
