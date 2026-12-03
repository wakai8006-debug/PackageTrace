"""Explicit, scoped Telegram update-difference retention, coordinated by identity.

No chat data is persisted until a scope is enabled. Cursor commit follows the
signed event batch commit; retries reuse the same batch after an interrupted
checkpoint write. Update gaps are recorded and require an explicit new baseline.
"""
import asyncio
import copy
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
import uuid

from fastapi import Body,HTTPException
from telethon import utils
from telethon.tl import functions,types
from . import telegram_mgr as tm,account_isolation as iso,evidence_signing,message_index as index
from . import task_scheduler
from .process_lock import ProcessMutex

ACTIVE=('queued','checking','listening','retrying','stopping')


def config_path(entry):return iso.owned_file(entry,iso.root_for(entry)/'state/retention.json')


def lease_path(entry):return config_path(entry).with_suffix('.lock')


def externally_busy(entry):
    path=lease_path(entry)
    return path.exists() and ProcessMutex(path).locked()


def read_config(entry):
    row=tm._read_json(str(config_path(entry)),{})
    if row and (row.get('account_id')!=entry['account_id'] or row.get('case_id')!=entry['case_id']):
        raise ValueError('持续留存配置的案件账号归属异常')
    return row


def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf-8')


def batch_path(entry,batch_id):
    if not re.fullmatch('[0-9a-f]{64}',batch_id):raise ValueError('事件批次编号无效')
    path=iso.root_for(entry)/'events'/batch_id
    if path.resolve()!=path.absolute():raise ValueError('事件目录不能重定向')
    return path


def verify(name,batch_id):
    entry=iso.lookup(name);root=batch_path(entry,batch_id)
    check=evidence_signing.verify_file(str(root/'manifest.json'),str(root/'signature.json'))
    errors=list(check['errors']);manifest=tm._read_json(str(root/'manifest.json'),{})
    if manifest.get('account_id')!=entry['account_id'] or manifest.get('case_id')!=entry['case_id'] or manifest.get('batch_id')!=batch_id:
        errors.append('事件清单归属不一致')
    file=root/'records.json'
    if not file.is_file() or tm._sha256_file(str(file))!=manifest.get('records_sha256'):errors.append('事件文件缺失或哈希不符')
    return {'valid':not errors,'errors':errors,'checked_at':tm._now(),'batch_id':batch_id}


def seal(entry,cfg,before,after,events,stream):
    from .tg_quality import VERSION
    identity={'account_id':entry['account_id'],'case_id':entry['case_id']}
    batch_id=hashlib.sha256(canonical([identity,cfg['scope_id'],stream,before,after,events])).hexdigest()
    root=batch_path(entry,batch_id)
    if (root/'manifest.json').is_file():
        if not verify(entry['name'],batch_id)['valid']:raise ValueError('重复事件批次校验失败，已停止留存')
        return batch_id
    observed=datetime.now(timezone.utc).isoformat()
    data={'schema_version':1,'tool_version':VERSION,'batch_id':batch_id,'account':identity,'scope_id':cfg['scope_id'],
          'dialog_ids':cfg['dialog_ids'],'observed_at':observed,'stream':stream,'cursor_before':before,
          'cursor_after':after,'events':events,'note':'时间为本机观察时间；删除事件不提供原消息内容，也不表示精确删除时间。'}
    content=canonical(data)
    if shutil.disk_usage(iso.root_for(entry)).free<len(content)*3+128*1024*1024:
        raise ValueError('空间不足，事件位置未推进；请释放空间后继续')
    root.mkdir(parents=True,exist_ok=True)
    tm._write_json_atomic(str(root/'records.json'),data)
    manifest={'schema_version':1,'tool_version':VERSION,'batch_id':batch_id,**identity,'scope_id':cfg['scope_id'],
              'records_sha256':tm._sha256_file(str(root/'records.json')),'observed_at':observed}
    pending=root/'manifest.pending.json'
    tm._write_json_atomic(str(pending),manifest)
    tm._write_json_atomic(str(root/'signature.json'),evidence_signing.sign_file(str(pending)))
    os.replace(pending,root/'manifest.json')
    return batch_id


def state_dict(state):
    return {'pts':state.pts,'qts':state.qts,'date':tm._tg_dt(state.date),'seq':state.seq}


def message_event(message,kind,pts=0):
    did=utils.get_peer_id(message.peer_id);row=tm._message_to_evidence(message)
    event={'kind':kind,'dialog_id':did,'message_id':int(message.id),'message':row,'pts':pts,
           'raw_message':tm._tl_jsonable(message)}
    event['event_id']=hashlib.sha256(canonical(event)).hexdigest()
    return event


def extract(entry,cfg,result,channel_id=None):
    allowed=set(cfg['dialog_ids']);events=[];known={};ambiguous=0
    def add(message,kind,pts=0):
        if message is None or type(message).__name__=='MessageEmpty':return
        did=utils.get_peer_id(message.peer_id)
        if did not in allowed:return
        event=message_event(message,kind,pts);events.append(event)
        known.setdefault(int(message.id),set()).add(did)
    for m in getattr(result,'new_messages',[]):add(m,'new')
    for update in sorted(getattr(result,'other_updates',[]),key=lambda x:getattr(x,'pts',0)):
        kind=type(update).__name__
        if kind in ('UpdateEditMessage','UpdateEditChannelMessage'):add(update.message,'edit',update.pts)
        elif kind in ('UpdateNewMessage','UpdateNewChannelMessage'):add(update.message,'new',update.pts)
        elif kind in ('UpdateDeleteMessages','UpdateDeleteChannelMessages'):
            explicit=utils.get_peer_id(types.PeerChannel(update.channel_id)) if kind=='UpdateDeleteChannelMessages' else None
            for mid in update.messages:
                if explicit is not None:matches=[explicit] if explicit in allowed else []
                else:
                    # Common deletion updates omit the peer. Never guess the
                    # chat from the number alone, or leak IDs from other scopes.
                    common={d for d in allowed if d>-1000000000000}
                    matches=(set(known.get(mid,set())) & common)|set(index.known_dialogs(entry,mid,common))
                    matches=list(matches)
                if len(matches)!=1:
                    if explicit is None:ambiguous+=1
                    continue
                event={'kind':'delete','dialog_id':matches[0],'message_id':mid,'pts':update.pts,
                       'pts_count':update.pts_count,'update_type':kind,'message':{'id':mid}}
                event['event_id']=hashlib.sha256(canonical(event)).hexdigest();events.append(event)
    if ambiguous:events.append({'kind':'unattributed','count':ambiguous,'note':'收到无法唯一归属的普通聊天删除编号；未保存编号，不能断言属于所选会话。'})
    return events


class GapError(ValueError):pass


class RetentionManager:
    def __init__(self):
        self.lock=threading.RLock();self.active={};self.runs={};self.closing=False;self.leases={}

    def status(self,name):
        entry=iso.lookup(name)
        with self.lock:
            row=copy.deepcopy(self.active.get(entry['account_id']) or read_config(entry) or {'state':'idle','dialog_ids':[]})
            if entry['account_id'] not in self.active and row.get('state') in ACTIVE and not externally_busy(entry):
                row.update(state='paused',message='程序已退出，留存已暂停；继续后尝试补取更新')
            return row

    def update(self,aid,**values):
        with self.lock:
            row=copy.deepcopy(self.active[aid]);row.update(values,updated_at=tm._now())
            tm._write_json_atomic(str(config_path(iso.lookup(aid))),row)
            self.active[aid]=row
            return copy.deepcopy(row)

    def start(self,name,payload):
        entry=iso.lookup(name);iso.require_link(entry)
        if iso.identity_owner(entry).get('status')=='revoked':raise ValueError('请先重新授权账号')
        ids=payload.get('dialog_ids')
        if not isinstance(ids,list) or not 1<=len(ids)<=20:raise ValueError('请选择 1–20 个会话开启持续留存')
        ids=sorted(set(tm._dialog_id_int(d) for d in ids));aid=entry['account_id'];identity=iso.identity_id(entry)
        interval=tm._bounded_int(payload.get('interval'),10,lo=5,hi=300,field='interval')
        with self.lock:
            if self.closing:raise ValueError('程序正在退出')
            run=self.runs.get(identity)
            if run and run['thread'].is_alive() and run['stop'].is_set():raise ValueError('上次连接正在结束，请稍后继续')
            if aid in self.active and self.active[aid]['state'] in ACTIVE:raise ValueError('此案件已在持续留存，请先暂停再修改范围')
            old=read_config(entry);reset=payload.get('reset') is True
            if old.get('needs_reset') and not reset:raise ValueError('服务端更新存在缺口；请核对后选择从现在重新开始')
            if aid in self.leases:raise ValueError('上次连接正在结束，请稍后继续')
            lease=ProcessMutex(lease_path(entry))
            if not lease.acquire(False):raise ValueError('此案件账号已在其他程序中持续留存')
            self.leases[aid]=lease
            same=old.get('dialog_ids')==ids and not reset
            self.active[aid]={**(old if same else {}),'account_id':aid,'case_id':entry['case_id'],
                'identity_id':identity,'dialog_ids':ids,'interval':interval,'scope_id':old.get('scope_id') if same else uuid.uuid4().hex,
                'cursors':old.get('cursors',{}) if same else {},'state':'queued','message':'等待建立更新位置',
                'error':'','needs_reset':False,'next_at':0,'retry_attempt':0}
            try:self.update(aid)
            except BaseException:
                self.leases.pop(aid).release();self.active.pop(aid,None);raise
            run=self.runs.get(identity)
            if not run or not run['thread'].is_alive():
                stop=threading.Event();thread=threading.Thread(target=self.run,args=(identity,stop),daemon=True)
                self.runs[identity]={'stop':stop,'thread':thread};thread.start()
        return self.status(aid)

    def stop(self,name):
        aid=iso.lookup(name)['account_id']
        with self.lock:
            row=self.active.get(aid)
            if row and row['state'] in ACTIVE:
                self.update(aid,state='stopping',message='正在暂停并保存已收到的事件')
                identity=row['identity_id']
                if not any(r['identity_id']==identity and r['state'] in ACTIVE and r['state']!='stopping' for r in self.active.values()):
                    if identity in self.runs:self.runs[identity]['stop'].set()
        return self.status(aid)

    def busy(self,ref=None):
        identity=iso.identity_id(iso.lookup(ref)) if ref else None
        with self.lock:
            if any(r['state'] in ACTIVE and (identity is None or r['identity_id']==identity) for r in self.active.values()):return True
        return any(externally_busy(e) for e in tm._registry().values() if identity is None or iso.identity_id(e)==identity)

    def commit(self,aid,stream,before,after,events):
        with self.lock:
            cfg=copy.deepcopy(self.active[aid]);entry=iso.lookup(aid);iso.require_link(entry)
            bid=seal(entry,cfg,before,after,events,stream) if events or before is None else ''
            # Checkpoint after sealed evidence. If indexing fails, records remain
            # available and can be rebuilt; source commit must not be lost.
            cursors=copy.deepcopy(cfg['cursors']);cursors[stream]=after
            self.update(aid,cursors=cursors,last_batch_id=bid or cfg.get('last_batch_id',''),
                        last_checked_at=tm._now(),events=int(cfg.get('events',0))+sum(e['kind'] in ('new','edit','delete') for e in events))
        if bid:
            try:
                index.ingest_file(entry,'events',bid,batch_path(entry,bid)/'records.json',create=True)
                if cfg.get('index_error'):self.update(aid,index_error='')
            except Exception as exc:
                index.note_error(entry)
                self.update(aid,index_error=str(exc))

    async def cycle(self,identity,stop):
        from .tg_workspace import memory_client
        with self.lock:ids=[aid for aid,r in self.active.items() if r['identity_id']==identity and r['state'] in ACTIVE and r['state']!='stopping' and r.get('next_at',0)<=time.time()]
        if not ids:return
        entry=iso.lookup(ids[0]);memo={}
        def waiting(reason):
            for aid in ids:
                if self.active[aid]['state']!='stopping':self.update(aid,state='queued',message=reason)
        async with task_scheduler.lease(entry,cancel=stop,on_wait=waiting,kind='retention'):
            client=memory_client(entry['name'])
            try:
                await asyncio.wait_for(client.connect(),30)
                if not await client.is_user_authorized():raise ValueError('授权已失效，请重新登录')
                wanted={d for aid in ids for d in self.active[aid]['dialog_ids']};dialogs={}
                async for d in client.iter_dialogs(limit=None):
                    if int(d.id) in wanted:dialogs[int(d.id)]=d
                    if len(dialogs)==len(wanted):break
                async def call(key,request):
                    if key not in memo:memo[key]=await asyncio.wait_for(client(request),30)
                    return memo[key]
                for aid in ids:
                    if stop.is_set() or self.active[aid]['state']=='stopping':continue
                    try:
                        cfg=self.status(aid);account=iso.lookup(aid);iso.require_link(account)
                        if set(cfg['dialog_ids'])-set(dialogs):raise ValueError('部分所选会话当前无法访问，请核对范围')
                        self.update(aid,state='checking',message='正在读取消息变化')
                        if not index.path_for(account).exists():await asyncio.to_thread(index.rebuild,aid)
                        delay=cfg['interval']
                        streams=['common'] if any(not dialogs[d].is_channel for d in cfg['dialog_ids']) else []
                        streams += [str(d) for d in cfg['dialog_ids'] if dialogs[d].is_channel]
                        for stream in streams:
                            if stop.is_set() or self.active[aid]['state']=='stopping':break
                            before=self.active[aid]['cursors'].get(stream)
                            if before is None:
                                if stream=='common':after=state_dict(await call('state',functions.updates.GetStateRequest()))
                                else:
                                    full=await call(('full',stream),functions.channels.GetFullChannelRequest(dialogs[int(stream)].input_entity))
                                    pts=getattr(full.full_chat,'pts',None)
                                    if pts is None:raise ValueError('该会话未提供更新位置，暂不能持续留存')
                                    after={'pts':pts}
                                self.commit(aid,stream,None,after,[{'kind':'baseline','note':'从此次服务端更新位置开始留存；此前历史需另行采集。'}]);continue
                            if stream=='common':
                                request=functions.updates.GetDifferenceRequest(pts=before['pts'],qts=before['qts'],date=datetime.fromisoformat(before['date']),pts_limit=1000,pts_total_limit=10000)
                            else:request=functions.updates.GetChannelDifferenceRequest(channel=dialogs[int(stream)].input_entity,filter=types.ChannelMessagesFilterEmpty(),pts=before['pts'],limit=100,force=True)
                            result=await call((stream,canonical(before)),request);kind=type(result).__name__
                            if kind=='DifferenceSlice' or (stream!='common' and not getattr(result,'final',True)):delay=.1
                            if kind in ('DifferenceTooLong','ChannelDifferenceTooLong'):
                                bid=seal(account,cfg,before,before,[{'kind':'gap','note':'服务端更新差异过长，无法证明中间事件连续；保存位置未推进。'}],stream)
                                self.update(aid,needs_reset=True,last_batch_id=bid)
                                raise GapError('服务端已无法补齐这段更新，请核对缺口后重新建立起点')
                            if stream=='common':
                                if kind=='DifferenceEmpty':after={**before,'date':tm._tg_dt(result.date),'seq':result.seq}
                                elif kind in ('Difference','DifferenceSlice'):after=state_dict(getattr(result,'state',None) or result.intermediate_state)
                                else:raise ValueError('收到无法识别的更新类型，保存位置未推进')
                            else:
                                if kind not in ('ChannelDifference','ChannelDifferenceEmpty'):raise ValueError('收到无法识别的频道更新类型')
                                after={'pts':result.pts}
                            if after['pts']<before['pts']:raise ValueError('服务端更新位置倒退，已保留原位置并暂停，请核对账号状态')
                            events=extract(account,cfg,result,None if stream=='common' else int(stream))
                            for e in events:
                                if e.get('dialog_id') in dialogs:e['dialog_name']=dialogs[e['dialog_id']].name
                            self.commit(aid,stream,before,after,events)
                        if self.active[aid]['state']!='stopping':self.update(aid,state='listening',message='持续留存已开启，等待下一次更新',error='',next_at=time.time()+delay,retry_attempt=0)
                    except Exception as exc:self.failed(aid,exc)
            finally:await client.disconnect()

    def failed(self,aid,exc):
        if self.active[aid]['state']=='stopping':return
        with self.lock:self.active[aid].update(error_type=type(exc).__name__,last_failed_at=tm._now())
        from .tg_workspace import retry_delay
        attempt=self.active[aid].get('retry_attempt',0);delay=retry_delay(exc,attempt)
        try:
            if delay is not None and attempt<3:self.update(aid,state='retrying',error=str(exc),message='连接暂时失败，保留读取位置等待重试',next_at=time.time()+delay,retry_attempt=attempt+1)
            else:self.update(aid,state='error',error=str(exc),message=str(exc),next_at=0)
        except OSError:
            with self.lock:self.active[aid].update(state='error',error=str(exc),message='无法保存运行状态，已暂停；请检查磁盘空间及写入权限',next_at=0)

    def run(self,identity,stop):
        try:
            while not stop.is_set():
                with self.lock:
                    for aid,r in list(self.active.items()):
                        if r['identity_id']==identity and r['state']=='stopping':self.update(aid,state='paused',message='持续留存已暂停，事件文件保留')
                        if r['identity_id']==identity and self.active[aid]['state'] not in ACTIVE and aid in self.leases:self.leases.pop(aid).release()
                    if not any(r['identity_id']==identity and r['state'] in ACTIVE for r in self.active.values()):break
                async def bounded():
                    with self.lock:
                        self.runs[identity].update(loop=asyncio.get_running_loop(),task=asyncio.current_task())
                    if stop.is_set():return
                    await asyncio.wait_for(self.cycle(identity,stop),90)
                try:asyncio.run(bounded())
                except asyncio.CancelledError:pass
                except Exception as exc:
                    for aid,r in list(self.active.items()):
                        if r['identity_id']==identity and r['state'] in ACTIVE:self.failed(aid,exc)
                stop.wait(.5)
        finally:
            with self.lock:
                for aid,r in list(self.active.items()):
                    if r['identity_id']==identity:
                        try:
                            if r['state'] in ACTIVE:self.update(aid,state='paused',message='持续留存已暂停；继续后尝试补取更新',next_at=0)
                        except OSError:self.active[aid].update(state='paused',message='已暂停；运行状态未能写入，请检查磁盘空间',next_at=0)
                        finally:
                            if aid in self.leases:self.leases.pop(aid).release()

    def shutdown(self):
        with self.lock:
            self.closing=True
            for run in self.runs.values():
                run['stop'].set()
                loop=run.get('loop');task=run.get('task')
                if loop and not loop.is_closed() and task and not task.done():loop.call_soon_threadsafe(task.cancel)
        for run in self.runs.values():run['thread'].join(12)


def install(app, *, parent=True):
    manager=RetentionManager() if parent else None
    app.state.retention=manager
    def service():
        if manager is None:raise HTTPException(403,'持续留存由本地身份协调器管理')
        return manager
    @app.get('/api/tg/retention/{name}')
    def status(name:str):return service().status(name)
    @app.post('/api/tg/retention/{name}')
    def start(name:str,payload:dict=Body(...)):return service().start(name,payload)
    @app.post('/api/tg/retention/{name}/stop')
    def stop(name:str):return service().stop(name)
    @app.get('/api/tg/events/{name}')
    def event_list(name:str,before:str='',limit:int=30):
        entry=iso.lookup(name);limit=tm._bounded_int(limit,30,lo=1,hi=100,field='limit');rows=[]
        for path in (iso.root_for(entry)/'events').glob('*/manifest.json'):
            row=tm._read_json(str(iso.owned_file(entry,path)),{})
            key=(row.get('observed_at') or '')+'|'+path.parent.name
            if before and key>=before:continue
            if row.get('account_id')!=entry['account_id'] or row.get('case_id')!=entry['case_id']:raise ValueError('事件清单归属异常')
            rows.append({'batch_id':path.parent.name,'observed_at':row.get('observed_at'),'scope_id':row.get('scope_id'),'cursor':key})
        rows.sort(key=lambda r:r['cursor'],reverse=True)
        return {'items':rows[:limit],'has_more':len(rows)>limit,'cursor':rows[limit-1]['cursor'] if len(rows)>limit else ''}
    @app.get('/api/tg/events/{name}/{batch_id}')
    def event_batch(name:str,batch_id:str):
        check=verify(name,batch_id)
        if not check['valid']:raise ValueError('事件批次校验失败：'+'；'.join(check['errors']))
        return {'data':tm._read_json(str(batch_path(iso.lookup(name),batch_id)/'records.json'),{}),'verification':check}
    return manager
