"""Explicit, scoped offline delivery. Originals and credentials are never copied wholesale."""
import copy
from datetime import datetime
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
import uuid

from fastapi import Body, HTTPException
from . import telegram_mgr as tm, account_isolation as iso, message_index as index, evidence_signing
from .process_lock import ProcessMutex
from .storage_manager import destination, plain

RESERVE = 128*1024**2
NOTE = '按范围生成的派生交付副本；原始批次未修改。此签名证明交付文件的完整性，不证明远端内容真实或历史完整。来源哈希须与保管的原始批次核对。'


def encoded(value): return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',',':')).encode('utf-8')
def state_path(entry): return iso.owned_file(entry,iso.root_for(entry)/'state/delivery.json')
def lease_for(entry): return ProcessMutex(state_path(entry).with_suffix('.lock'))
def busy(entry): return state_path(entry).with_suffix('.lock').exists() and lease_for(entry).locked()


def scope(value):
    ids=value.get('dialog_ids') or []
    if not isinstance(ids,list) or len(ids)>100 or any(isinstance(i,bool) or not isinstance(i,int) for i in ids):raise ValueError('会话范围无效')
    selected=value.get('messages') or []
    if not isinstance(selected,list) or len(selected)>1000:raise ValueError('最多选定 1000 条消息')
    for pair in selected:
        if not isinstance(pair,list) or len(pair)!=2 or any(isinstance(i,bool) or not isinstance(i,int) for i in pair) or pair[1]<=0:raise ValueError('选定消息编号无效')
        if ids and pair[0] not in ids:raise ValueError('选定消息超出会话范围')
    dates=[]
    for key in ('date_from','date_to'):
        raw=str(value.get(key) or '')
        try:stamp=datetime.fromisoformat(raw.replace('Z','+00:00')).timestamp() if raw else None
        except (ValueError,OverflowError):raise ValueError('交付日期格式无效')
        dates.append(stamp)
    if all(x is not None for x in dates) and dates[0]>dates[1]:raise ValueError('起始时间不能晚于截止时间')
    return {'dialog_ids':sorted(set(ids)), 'messages':sorted(set(tuple(p) for p in selected)),
            'date_from':dates[0], 'date_to':dates[1], 'media':value.get('media',True) is True}


def collect(entry, selection):
    records=[]; deletions=[]; gaps=[]; source_rows=[]; source_paths={}; media={}; raw_needed={}
    keys=set(selection['messages']); dialogs=set(selection['dialog_ids'])
    def accepted(did,m):
        mid=int(m['id'])
        if dialogs and did not in dialogs or keys and (did,mid) not in keys:return False
        date=tm._parse_epoch(m['date']) if m.get('date') else None
        if selection['date_from'] is not None and (date is None or date<selection['date_from']):return False
        if selection['date_to'] is not None and (date is None or date>selection['date_to']):return False
        return True
    for kind,sid,path in index.sources(entry):
        payload,digest=index.read_source(entry,kind,sid,path)
        owner=payload.get('account') or {}
        if any(owner.get(k) and owner[k]!=entry[k] for k in ('account_id','case_id')):raise ValueError('来源案件账号归属不一致')
        if kind=='events' and payload.get('batch_id')!=sid or kind=='batch' and payload.get('acquisition_id') and payload['acquisition_id']!=sid:raise ValueError('来源编号不一致')
        observed=payload.get('observed_at') or payload.get('finished_at') or payload.get('created_at') or ''
        stamp=tm._parse_epoch(observed) or 0
        sequence=int(payload.get('seal_sequence') or 0)
        source_rows.append({'kind':kind,'id':sid,'sha256':digest,'signed':not sid.startswith('legacy_'),
                            'reported_errors':len(payload.get('errors') or [])})
        source_paths[(kind,sid)]=path
        values=payload.get('events',[]) if kind=='events' else [
            {'kind':'snapshot','dialog_id':d['id'],'dialog_name':d.get('name',''),'message':m,'message_id':m['id']}
            for d in payload.get('dialogs',[]) for m in d.get('messages',[])]
        for n,event in enumerate(values):
            did=event.get('dialog_id'); m=event.get('message') or {'id':event.get('message_id')}
            if event['kind'] not in ('new','edit','delete','snapshot'):
                if not dialogs or set(payload.get('dialog_ids',[])) & dialogs:
                    gaps.append({'source_id':sid,'observed_at':observed,'kind':event['kind'],
                                 'note':'此来源报告更新缺口或无法归属的变化，请核对原始批次；不能推断缺失内容。'})
                continue
            did=int(did)
            row={'source_kind':kind,'source_id':sid,'source_sha256':digest,'observed_at':observed,
                 'order':[stamp,sequence,sid,n], 'dialog_id':did,'dialog_name':event.get('dialog_name') or str(did),
                 'kind':event['kind'],'message':copy.deepcopy(m)}
            if event.get('raw_message'):row['raw_message']=event['raw_message']
            if event['kind']=='delete':
                if (not dialogs or did in dialogs) and (not keys or (did,int(m['id'])) in keys):deletions.append(row)
            elif accepted(did,m): records.append(row)
            if len(records)+len(deletions)>50000:raise ValueError('本次范围超过 50000 条版本记录，请缩小会话或时间范围分次交付')
    selected_keys={(r['dialog_id'],int(r['message']['id'])) for r in records}
    for did,mid in keys-selected_keys:
        gaps.append({'dialog_id':did,'message_id':mid,'kind':'selected_message_not_in_time_range_or_not_acquired'})
    records.extend(r for r in deletions if (r['dialog_id'],int(r['message']['id'])) in selected_keys or (selection['date_from'] is None and selection['date_to'] is None))
    records.sort(key=lambda r:r['order'])
    latest={}
    for row in records:
        key=(row['dialog_id'],int(row['message']['id']));m=row['message']
        old=latest.get(key)
        latest[key]={**row,'message':copy.deepcopy(old['message'] if row['kind']=='delete' and old else m),'deleted':row['kind']=='delete'}
        ref=m.get('raw_ref') or {}
        if ref.get('file') and ref.get('record'):
            raw_needed.setdefault((row['source_kind'],row['source_id'],ref['file']),{})[ref['record']]=(row,ref)
        if selection['media'] and m.get('media_file'):
            source=iso.owned_file(entry,tm._resolve_archive_reference(m['media_file']))
            digest=m.get('media_sha256')
            if source.is_file() and digest and tm._sha256_file(str(source))==digest:
                suffix=source.suffix.lower()
                if not re.fullmatch(r'\.[a-z0-9]{1,10}',suffix):suffix='.bin'
                dest='attachments/'+digest+suffix
                row['attachment']=dest;latest[key]['attachment']=dest
                media[dest]={'source':str(source),'sha256':digest,'bytes':source.stat().st_size}
            else:row['attachment_missing']='附件不存在或哈希不符，未交付此附件';gaps.append({'dialog_id':key[0],'message_id':key[1],'kind':'attachment_missing'})
        elif m.get('media') and not m.get('media_file'):
            gaps.append({'dialog_id':key[0],'message_id':key[1],'kind':'attachment_not_acquired'})
    for (kind,sid,relative),wanted in raw_needed.items():
        base=source_paths[(kind,sid)].parent
        raw=iso.owned_file(entry,base/relative)
        if not raw.is_relative_to(base):raise ValueError('原始字段路径超出批次')
        manifest=tm._read_json(str(base/'manifest.json'),{})
        expected=manifest.get('files',{}).get(relative)
        if not raw.is_file() or not expected or tm._sha256_file(str(raw))!=expected:
            gaps.append({'source_id':sid,'kind':'raw_records_unverified'});continue
        with raw.open(encoding='utf-8') as stream:
            for line in stream:
                obj=json.loads(line);item=wanted.get(obj.get('record'))
                if item:
                    row,ref=item
                    if obj.get('payload_sha256')!=ref.get('payload_sha256'):raise ValueError('原始消息引用校验失败')
                    row['raw_record']=obj
    if not records:raise ValueError('所选范围没有已取得的消息版本')
    used={(r['source_kind'],r['source_id']) for r in records}
    sources=[r for r in source_rows if (r['kind'],r['id']) in used]
    for source in sources:
        if source['reported_errors']:gaps.append({'source_id':source['id'],'kind':'source_reported_errors','note':'对应原始批次报告采集异常，请核对原始范围与质量报告。'})
        if not source['signed']:gaps.append({'source_id':source['id'],'kind':'legacy_unsigned_source'})
    # Hash every input in the reviewed plan: concurrent new evidence requires a fresh preview.
    digest=hashlib.sha256(encoded([selection,source_rows,media])).hexdigest()
    size=sum(v['bytes'] for v in media.values())+sum(len(encoded(r))*8 for r in records)+1024**2
    return {'records':records,'messages':list(latest.values()),'gaps':gaps,'sources':sources,'media':media,'digest':digest,'bytes':size}


def page_html(rows, title, prefix=''):
    esc=html.escape
    out=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src \'self\' data:; media-src \'self\'"><title>'+esc(title)+'</title><style>body{max-width:1000px;margin:40px auto;padding:0 24px;font:16px/1.7 system-ui;color:#263552;background:#f7f7fc}article{background:white;padding:24px;margin:16px 0;border:1px solid #dde0ef;border-radius:12px}pre{white-space:pre-wrap;overflow-wrap:anywhere}small{color:#65718c}a{color:#6654bb}</style><h1>'+esc(title)+'</h1><p>'+esc(NOTE)+'</p><p><a href="'+prefix+'index.html">交付首页</a></p>']
    for row in rows:
        m=row['message'];out.append('<article><strong>'+esc(str(row['dialog_name']))+' · #'+str(m['id'])+'</strong><p><small>'+esc(str(m.get('date') or '消息时间未取得'))+' · '+esc(row['kind'])+(' · 已观察到删除' if row.get('deleted') else '')+'</small></p><pre>'+esc(str(m.get('text') or '（无正文）'))+'</pre><small>来源 '+esc(row['source_id'])+'</small>')
        if row.get('attachment'):out.append('<p><a href="'+prefix+esc(row['attachment'],quote=True)+'" download>已校验附件</a></p>')
        out.append('</article>')
    return ''.join(out)+'</html>'


VERIFY_SCRIPT = '''# Python 3; signatures additionally require cryptography.
import argparse, hashlib, json
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--trusted-key-sha256',required=True);a=p.parse_args()
root=Path(__file__).resolve().parent
assert not (root/'INCOMPLETE.txt').exists(), 'Delivery incomplete'
manifest=root/'manifest.json';s=json.loads((root/'signature.json').read_bytes())
assert hashlib.sha256(s['public_key_pem'].encode()).hexdigest()==a.trusted_key_sha256, 'Untrusted public key'
from cryptography.hazmat.primitives.serialization import load_pem_public_key
import base64
load_pem_public_key(s['public_key_pem'].encode()).verify(base64.b64decode(s['signature_base64']),manifest.read_bytes())
for r in json.loads(manifest.read_bytes())['files']:
    file=(root/r['path']).resolve();assert file.is_relative_to(root), 'Invalid path'
    h=hashlib.sha256()
    with file.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    assert h.hexdigest()==r['sha256'],r['path']
print('PASS: signature and all listed file hashes; remote truth/completeness not assessed.')
'''


class DeliveryManager:
    def __init__(self): self.plans={};self.runs={};self.guard=threading.Lock()
    def preview(self,name,value):
        entry=iso.lookup(name);selection=scope(value);data=collect(entry,selection)
        token=uuid.uuid4().hex
        raw=value.get('target') or str(Path.home()/'Documents'/('TG证据-'+entry['account_id'][:8]+'-'+token[:8]))
        target=destination(entry['case_id'],raw);free=shutil.disk_usage(target.parent).free
        plan={'account_id':entry['account_id'],'case_id':entry['case_id'],'scope':selection,'digest':data['digest'],
              'target':str(target),'expires':time.time()+1200,'token':token}
        with self.guard:
            self.plans={k:v for k,v in self.plans.items() if v['expires']>time.time()};self.plans[token]=plan
        return {**plan,'messages':len(data['messages']),'versions':len(data['records']),'attachments':len(data['media']),
                'gaps':len(data['gaps']),'estimated_bytes':data['bytes'],'required_bytes':data['bytes']+RESERVE,
                'free_bytes':free,'enough_space':free>=data['bytes']+RESERVE,'note':NOTE}
    def status(self,name):
        entry=iso.lookup(name);row=tm._read_json(str(state_path(entry)),{'state':'idle'})
        if row.get('account_id') and row['account_id']!=entry['account_id']:raise ValueError('交付记录归属不一致')
        if row.get('state') in ('preparing','copying') and not busy(entry):row.update(state='interrupted',message='上次交付中断，目录不视为完成；请重新预览，生成新的交付文件夹。')
        return row
    def start(self,name,token):
        entry=iso.lookup(name);aid=entry['account_id']
        with self.guard:
            plan=self.plans.get(token)
            if not plan or plan['account_id']!=aid or plan['expires']<time.time():raise ValueError('预览已失效或不属于此账号，请重新预览')
            lease=lease_for(entry)
            if not lease.acquire(False):raise ValueError('此账号的文件夹交付正在进行')
            stop=threading.Event()
            def update(**kw):
                row.update(kw,updated_at=tm._now());tm._write_json_atomic(str(state_path(entry)),row)
            row={'state':'preparing','account_id':aid,'case_id':entry['case_id'],'target':plan['target'],'started_at':tm._now(),'done_bytes':0}
            try:update()
            except BaseException:lease.release();raise
            def work():
                try:
                    data=collect(entry,plan['scope'])
                    if data['digest']!=plan['digest']:raise ValueError('预览后来源发生变化，请重新预览范围')
                    target=destination(entry['case_id'],plan['target'])
                    if shutil.disk_usage(target.parent).free<data['bytes']+RESERVE:raise ValueError('交付磁盘空间不足')
                    target.mkdir();(target/'INCOMPLETE.txt').write_text('交付未完成，请勿作为完整交付包使用。',encoding='utf-8')
                    update(state='copying',total_bytes=data['bytes'])
                    files=[]
                    def check(n=0):
                        if stop.is_set():raise InterruptedError('已取消交付，原件保留；此输出目录未完成')
                        if shutil.disk_usage(target).free<n+RESERVE:raise OSError('交付磁盘剩余空间不足，输出目录未完成')
                    def add(relative,content):
                        check(len(content));p=target/relative;p.parent.mkdir(parents=True,exist_ok=True)
                        with p.open('xb') as f:f.write(content);f.flush();os.fsync(f.fileno())
                        files.append({'path':relative,'sha256':hashlib.sha256(content).hexdigest(),'bytes':len(content)})
                    for relative,media in data['media'].items():
                        check();src=iso.owned_file(entry,media['source']);dst=target/relative;dst.parent.mkdir(exist_ok=True)
                        digest=hashlib.sha256()
                        with src.open('rb') as f,dst.open('xb') as out:
                            while chunk:=f.read(1024**2):
                                check(len(chunk));out.write(chunk);digest.update(chunk);row['done_bytes']+=len(chunk)
                            out.flush();os.fsync(out.fileno())
                        if digest.hexdigest()!=media['sha256']:raise ValueError('复制附件校验失败，交付未完成')
                        files.append({'path':relative,'sha256':digest.hexdigest(),'bytes':dst.stat().st_size});update()
                    for field in ('records','messages','gaps','sources'):
                        add(field+'.jsonl',b''.join(encoded(r)+b'\n' for r in data[field]))
                    links=[]
                    for n in range(0,len(data['messages']),500):
                        filename=f'pages/messages-{n//500+1}.html';links.append('<p><a href="'+filename+'">消息 '+str(n+1)+'–'+str(min(n+500,len(data['messages'])))+'</a></p>')
                        add(filename,page_html(data['messages'][n:n+500],'已取得消息','../').encode())
                    links.append('<h2>历史版本与变化观察</h2>')
                    for n in range(0,len(data['records']),500):
                        filename=f'pages/versions-{n//500+1}.html';links.append('<p><a href="'+filename+'">版本记录 '+str(n+1)+'–'+str(min(n+500,len(data['records'])))+'</a></p>')
                        add(filename,page_html(data['records'][n:n+500],'消息版本与观察记录','../').encode())
                    add('index.html',(page_html([],'TG 证据交付')[:-7]+'<p>案件 '+html.escape(entry['case_id'])+' · 账号 '+html.escape(aid)+'</p><p>'+str(len(data['messages']))+' 条消息 · '+str(len(data['records']))+' 条版本 · '+str(len(data['gaps']))+' 项待核对</p>'+''.join(links)+'<p><a href="records.jsonl" download>版本及已取得原始字段</a> · <a href="gaps.jsonl" download>缺口清单</a> · <a href="sources.jsonl" download>来源摘要</a></p></html>').encode())
                    add('verify.py',VERIFY_SCRIPT.encode())
                    add('说明.txt',(NOTE+'\nrecords.jsonl 保留本范围内的版本与取得的原始字段。gaps.jsonl 记录未取得附件等情况。未包含完整原始批次，不能用原批次签名直接验证摘录。\n离线验证需 Python 3 与 cryptography：python verify.py --trusted-key-sha256 <另行核对的工具公钥指纹>\n不要只信任交付目录里自带的公钥。\n').encode())
                    manifest={'schema':1,'account_id':aid,'case_id':entry['case_id'],'scope':plan['scope'],
                              'created_at':tm._now(),'derived':True,'note':NOTE,'files':files}
                    check();tm._write_json_atomic(str(target/'manifest.pending.json'),manifest)
                    signature=evidence_signing.sign_file(str(target/'manifest.pending.json'))
                    tm._write_json_atomic(str(target/'signature.json'),signature)
                    check();os.replace(target/'manifest.pending.json',target/'manifest.json')
                    (target/'INCOMPLETE.txt').unlink()
                    update(state='done',message='文件夹交付完成',public_key_sha256=signature['public_key_sha256'],files=len(files),finished_at=tm._now())
                except Exception as exc:
                    try:update(state='cancelled' if isinstance(exc,InterruptedError) else 'error',message=str(exc))
                    except OSError:pass
                finally:lease.release()
            thread=threading.Thread(target=work,daemon=True);self.runs[aid]={'thread':thread,'stop':stop};thread.start();self.plans.pop(token,None)
        return self.status(name)
    def shutdown(self):
        for run in self.runs.values():run['stop'].set()
        for run in self.runs.values():run['thread'].join(30)


def install(app,parent=True):
    manager=DeliveryManager() if parent else None;app.state.delivery=manager
    def get():
        if manager is None:raise HTTPException(403,'文件夹交付由主进程协调')
        return manager
    @app.post('/api/tg/delivery/{name}/preview')
    def preview(name:str,payload:dict=Body(...)):return get().preview(name,payload)
    @app.post('/api/tg/delivery/{name}')
    def start(name:str,payload:dict=Body(...)):return get().start(name,payload.get('token'))
    @app.get('/api/tg/delivery/{name}')
    def status(name:str):return get().status(name)
    @app.post('/api/tg/delivery/{name}/cancel')
    def cancel(name:str):
        run=get().runs.get(iso.lookup(name)['account_id'])
        if run:run['stop'].set()
        return get().status(name)
    @app.post('/api/tg/delivery/{name}/open')
    def open_folder(name:str):
        row=get().status(name)
        if not row.get('target'):raise ValueError('尚无交付目录')
        target=plain(row['target'])
        if not target.is_dir():raise ValueError('交付目录不存在')
        os.startfile(str(target));return {'opened':True}
    @app.post('/api/tg/delivery/{name}/verify')
    def verify(name:str):
        row=get().status(name)
        if row.get('state')!='done':raise ValueError('交付尚未完成')
        target=plain(row['target']);result=evidence_signing.verify_file(str(target/'manifest.json'),str(target/'signature.json'))
        if result['valid']:
            manifest=json.loads((target/'manifest.json').read_bytes())
            for file in manifest['files']:
                p=plain(target/file['path'])
                if not p.is_relative_to(target) or not p.is_file() or tm._sha256_file(str(p))!=file['sha256']:result['errors'].append('文件校验失败：'+file['path'])
            result['valid']=not result['errors']
        return result
    return manager
