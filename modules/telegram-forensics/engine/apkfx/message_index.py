"""Rebuildable, account-owned SQLite index. Evidence files remain authoritative."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
import uuid

from fastapi import Body
from . import telegram_mgr as tm, account_isolation as iso, evidence_signing
from .process_lock import ProcessRLock, ProcessMutex

_locks = {}; _guard = threading.Lock(); _runs = {}


def path_for(entry):
    path = iso.root_for(entry)/'state/message-index.sqlite3'
    if path.resolve()!=path.absolute(): raise ValueError('索引路径不能重定向')
    return path


def lock_for(entry):
    path = path_for(entry)
    with _guard: return _locks.setdefault(str(path), ProcessRLock(lambda:path.with_suffix('.lock')))


def error_path(entry):return iso.owned_file(entry,path_for(entry).with_suffix('.error.json'))


def note_error(entry):
    # Operational metadata only; a later successful complete refresh clears it.
    try:tm._write_json_atomic(str(error_path(entry)),{'at':tm._now(),'message':'有已封存内容尚未加入索引，请更新本地索引后再核对结果'})
    except OSError:pass


SCHEMA = '''
CREATE TABLE owner(account_id TEXT,case_id TEXT);
CREATE TABLE sources(kind TEXT,id TEXT,digest TEXT,PRIMARY KEY(kind,id));
CREATE TABLE messages(id INTEGER PRIMARY KEY,dialog_id INTEGER,message_id INTEGER,dialog_name TEXT,
 date_ts REAL,date TEXT,text TEXT,sender_id TEXT,reply_id INTEGER,media TEXT,media_file TEXT,
 deleted INTEGER,observed TEXT,source_type TEXT,source_id TEXT,payload TEXT,UNIQUE(dialog_id,message_id));
CREATE INDEX message_timeline ON messages(date_ts DESC,dialog_id DESC,message_id DESC);
CREATE INDEX dialog_timeline ON messages(dialog_id,date_ts DESC,message_id DESC);
CREATE INDEX message_number ON messages(message_id);
CREATE TABLE versions(kind TEXT,source_id TEXT,dialog_id INTEGER,message_id INTEGER,event_key TEXT,
 observed TEXT,payload TEXT,event_kind TEXT,PRIMARY KEY(kind,source_id,dialog_id,message_id,event_key));
CREATE INDEX message_versions ON versions(dialog_id,message_id,observed DESC);
CREATE VIRTUAL TABLE search USING fts5(text,content='messages',content_rowid='id',tokenize='trigram');
CREATE TRIGGER messages_ai AFTER INSERT ON messages BEGIN INSERT INTO search(rowid,text) VALUES(new.id,new.text); END;
CREATE TRIGGER messages_ad AFTER DELETE ON messages BEGIN INSERT INTO search(search,rowid,text) VALUES('delete',old.id,old.text); END;
CREATE TRIGGER messages_au AFTER UPDATE ON messages BEGIN
 INSERT INTO search(search,rowid,text) VALUES('delete',old.id,old.text);
 INSERT INTO search(rowid,text) VALUES(new.id,new.text); END;
PRAGMA user_version=1;
'''


@contextmanager
def connect(entry, *, write=False, path=None):
    path = path or path_for(entry)
    if not write and not path.is_file(): raise ValueError('尚未建立索引，请先更新本地索引')
    if write: path.parent.mkdir(parents=True,exist_ok=True)
    db = sqlite3.connect(str(path) if write else path.as_uri()+'?mode=ro',uri=not write,timeout=10)
    db.row_factory=sqlite3.Row
    try:
        if write and db.execute('PRAGMA user_version').fetchone()[0]==0:
            db.executescript(SCHEMA);db.execute('INSERT INTO owner VALUES(?,?)',(entry['account_id'],entry['case_id']));db.commit()
        owner=db.execute('SELECT account_id,case_id FROM owner').fetchall()
        if len(owner)!=1 or tuple(owner[0])!=(entry['account_id'],entry['case_id']): raise ValueError('索引归属与案件账号不一致，请重建索引')
        yield db
        if write: db.commit()
    except sqlite3.DatabaseError as exc:
        raise ValueError('本地索引无法读取，请重建索引；原始文件保留') from exc
    finally: db.close()


def _put(db, kind, source, did, title, message, observed, event_kind='snapshot', event_key=''):
    mid=int(message['id']); text=str(message.get('text') or '')
    payload=json.dumps(message,ensure_ascii=False,separators=(',',':'))
    cur=db.execute('INSERT OR IGNORE INTO versions VALUES(?,?,?,?,?,?,?,?)',
                   (kind,source,did,mid,event_key,observed,payload,event_kind))
    if not cur.rowcount: return
    # Source directories are not chronological. Resolve latest observations
    # from versions so rebuilding after a deletion preserves the last known body.
    latest=db.execute('SELECT * FROM versions WHERE dialog_id=? AND message_id=? ORDER BY observed DESC LIMIT 1',(did,mid)).fetchone()
    observed=latest['observed'];event_kind=latest['event_kind'];kind=latest['kind'];source=latest['source_id']
    message=json.loads(latest['payload']);text=str(message.get('text') or '');payload=latest['payload']
    date=message.get('date') or ''; stamp=tm._parse_epoch(date) or 0
    if event_kind=='delete':
        old=db.execute("SELECT payload FROM versions WHERE dialog_id=? AND message_id=? AND event_kind!='delete' AND observed<=? ORDER BY observed DESC LIMIT 1",(did,mid,observed)).fetchone()
        if old:
            message={**json.loads(old[0]),'id':mid};text=str(message.get('text') or '')
            date=message.get('date') or '';stamp=tm._parse_epoch(date) or 0
            payload=json.dumps(message,ensure_ascii=False,separators=(',',':'))
    values=(did,mid,title,stamp,date,text,str(message.get('sender_id') or ''),message.get('reply_to_msg_id'),
            message.get('media') or '',message.get('media_file') or '',int(event_kind=='delete'),observed,kind,source,payload)
    db.execute('''INSERT INTO messages(dialog_id,message_id,dialog_name,date_ts,date,text,sender_id,reply_id,media,media_file,deleted,observed,source_type,source_id,payload)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(dialog_id,message_id) DO UPDATE SET
      dialog_name=excluded.dialog_name,date_ts=excluded.date_ts,date=excluded.date,text=excluded.text,sender_id=excluded.sender_id,
      reply_id=excluded.reply_id,media=excluded.media,media_file=excluded.media_file,deleted=excluded.deleted,
      observed=excluded.observed,source_type=excluded.source_type,source_id=excluded.source_id,payload=excluded.payload
      WHERE excluded.observed>=messages.observed''',values)


def ingest(db, entry, kind, source_id, data, digest):
    owner=data.get('account') or {}
    if (owner.get('account_id') and owner['account_id']!=entry['account_id']) or (owner.get('case_id') and owner['case_id']!=entry['case_id']):
        raise ValueError('来源文件中的案件账号不一致')
    old=db.execute('SELECT digest FROM sources WHERE kind=? AND id=?',(kind,source_id)).fetchone()
    if old:
        if old[0]!=digest: raise ValueError('已索引的来源文件发生变化，请先校验原件，再重建索引')
        return
    stamp=tm._parse_epoch(data.get('observed_at') or data.get('finished_at') or data.get('created_at')) or 0
    if kind=='batch' and data.get('acquisition_id') and data['acquisition_id']!=source_id:
        raise ValueError('来源批次编号与目录不一致')
    if kind=='events' and (data.get('batch_id')!=source_id or owner.get('account_id')!=entry['account_id'] or owner.get('case_id')!=entry['case_id']):
        raise ValueError('事件来源归属或编号不一致')
    observed=f'{stamp:020.6f}:{int(data.get("seal_sequence") or 0):012d}:{source_id}'
    if kind=='events':
        for n,event in enumerate(data.get('events',[])):
            if event.get('kind') not in ('new','edit','delete'):continue
            _put(db,kind,source_id,int(event['dialog_id']),event.get('dialog_name') or str(event['dialog_id']),
                 event.get('message') or {'id':event['message_id']},f'{observed}:{n:08d}',event['kind'],event['event_id'])
    else:
        for d in data.get('dialogs',[]):
            for m in d.get('messages',[]):
                _put(db,kind,source_id,int(d['id']),d.get('name') or str(d['id']),m,observed)
    db.execute('INSERT INTO sources VALUES(?,?,?)',(kind,source_id,digest))


def sources(entry):
    root=iso.root_for(entry)
    for path in sorted((root/'acquisitions').glob('*/result.json')):
        path=iso.owned_file(entry,path)
        if (path.parent/'manifest.json').is_file():yield 'batch',path.parent.name,path
    for path in sorted((root/'events').glob('*/records.json')):
        path=iso.owned_file(entry,path)
        if (path.parent/'manifest.json').is_file():yield 'events',path.parent.name,path
    legacy=Path(tm.ACCOUNTS_DIR)/'dumps'/tm._safe_component(entry['name'])
    for path in sorted(legacy.glob('dump_*.json')):
        yield 'batch','legacy_'+path.stem[5:],iso.owned_file(entry,path)


def ingest_file(entry,kind,source_id,path,*,create=False):
    if not create and not path_for(entry).exists():return
    path=iso.owned_file(entry,path)
    payload,digest=read_source(entry,kind,source_id,path)
    with lock_for(entry),connect(entry,write=True) as db:
        ingest(db,entry,kind,source_id,payload,digest)


def read_source(entry,kind,source_id,path):
    path=iso.owned_file(entry,path);content=path.read_bytes();digest=hashlib.sha256(content).hexdigest()
    if not source_id.startswith('legacy_'):
        manifest_path=iso.owned_file(entry,path.parent/'manifest.json')
        signature=iso.owned_file(entry,path.parent/'signature.json')
        check=evidence_signing.verify_file(str(manifest_path),str(signature))
        if not check['valid']:raise ValueError('来源清单签名校验失败，请核对批次 '+source_id)
        manifest=json.loads(manifest_path.read_bytes())
        expected=manifest.get('records_sha256') if kind=='events' else manifest.get('files',{}).get('result.json')
        if expected!=digest:raise ValueError('来源内容与封存哈希不一致，请核对批次 '+source_id)
    return json.loads(content),digest


def rebuild(name, *, reset=False, progress=None):
    entry=iso.lookup(name);path=path_for(entry)
    temporary=path.with_name('message-index.'+uuid.uuid4().hex+'.building.sqlite3') if reset else path
    start=time.monotonic();count=0
    try:
        with lock_for(entry):
            with connect(entry,write=True,path=temporary) as db:
                for kind,sid,source in sources(entry):
                    payload,digest=read_source(entry,kind,sid,source)
                    ingest(db,entry,kind,sid,payload,digest);count+=1
                    if progress:progress(count)
                total=db.execute('SELECT count(*) FROM messages').fetchone()[0]
            if reset:os.replace(temporary,path)
            error_path(entry).unlink(missing_ok=True)
        return {'messages':total,'sources':count,'elapsed_seconds':round(time.monotonic()-start,3)}
    finally:
        if reset and temporary.exists():temporary.unlink()


def known_dialogs(entry, message_id, allowed):
    if not path_for(entry).exists():return []
    with connect(entry) as db:
        return [r[0] for r in db.execute('SELECT dialog_id FROM messages WHERE message_id=?',(message_id,)) if r[0] in allowed]


def search(name, *, q='', dialog_id=0, date_from='', date_to='', cursor='', limit=60):
    entry=iso.lookup(name);limit=tm._bounded_int(limit,60,lo=1,hi=100,field='limit')
    q=str(q).strip()
    if len(q)>200:raise ValueError('关键词最多 200 字')
    where=[];args=[]
    if q:
        if len(q)>=3:
            where.append('m.id IN (SELECT rowid FROM search WHERE search MATCH ?)');args.append('"'+q.replace('"','""')+'"')
        else:
            where.append("m.text LIKE ? ESCAPE '\\'");args.append('%'+q.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%')
    if dialog_id:where.append('m.dialog_id=?');args.append(dialog_id)
    for val,op in ((date_from,'>='),(date_to,'<=')):
        if val:
            stamp=tm._parse_epoch(val)
            if not stamp:raise ValueError('日期格式无效')
            where.append('m.date_ts'+op+'?');args.append(stamp)
    if cursor:
        if len(cursor)>300:raise ValueError('翻页位置无效')
        try:
            pos=json.loads(cursor)
            if len(pos)!=4 or pos[0]!=entry['account_id']:raise ValueError()
            stamp,did,mid=float(pos[1]),int(pos[2]),int(pos[3])
        except (ValueError,TypeError,IndexError):raise ValueError('翻页位置与账号不一致')
        where.append('(m.date_ts,m.dialog_id,m.message_id)<(?,?,?)');args.extend((stamp,did,mid))
    sql='SELECT m.id,m.dialog_id,m.message_id,m.dialog_name,m.date_ts,m.date,substr(m.text,1,500) text,m.media,m.deleted,m.reply_id,m.source_type,m.source_id FROM messages m'
    if where:sql+=' WHERE '+' AND '.join(where)
    with connect(entry) as db:
        rows=[dict(r) for r in db.execute(sql+' ORDER BY m.date_ts DESC,m.dialog_id DESC,m.message_id DESC LIMIT ?',(*args,limit+1))]
    items=rows[:limit];last=items[-1] if items else None
    return {'items':items,'has_more':len(rows)>limit,'cursor':json.dumps([entry['account_id'],last['date_ts'],last['dialog_id'],last['message_id']]) if last and len(rows)>limit else ''}


def detail(name,dialog_id,message_id):
    entry=iso.lookup(name)
    with connect(entry) as db:
        row=db.execute('SELECT * FROM messages WHERE dialog_id=? AND message_id=?',(dialog_id,message_id)).fetchone()
        if not row:raise ValueError('本地索引中未取得此消息，可更新索引或检查原始批次')
        versions=[{**dict(v),'message':json.loads(v['payload'])} for v in db.execute('SELECT * FROM versions WHERE dialog_id=? AND message_id=? ORDER BY observed DESC LIMIT 100',(dialog_id,message_id))]
        for v in versions:v.pop('payload',None)
        return {'message':json.loads(row['payload']),'deleted':bool(row['deleted']),'versions':versions,'dialog_name':row['dialog_name'],'dialog_id':dialog_id}


def status(name):
    entry=iso.lookup(name);path=path_for(entry)
    run=_runs.get(str(path));state=dict(run['state']) if run else {'state':'idle'}
    if path.exists():
        try:
            with connect(entry) as db:
                state.update(messages=db.execute('SELECT count(*) FROM messages').fetchone()[0],sources=db.execute('SELECT count(*) FROM sources').fetchone()[0],available=True,bytes=path.stat().st_size)
        except ValueError:state.update(state='error',message='索引损坏或归属异常，请重建；原始文件不受影响',available=False)
    else:state['available']=False
    pending=tm._read_json(str(error_path(entry)),{})
    if pending:state.update(state='error',message=pending['message'],pending_since=pending.get('at'))
    if building(entry):state['state']='building'
    return state


def start(name,reset=False):
    entry=iso.lookup(name);key=str(path_for(entry))
    with _guard:
        old=_runs.get(key)
        if old and old['thread'].is_alive():raise ValueError('该账号索引正在更新')
        lease=ProcessMutex(path_for(entry).with_suffix('.building.lock'))
        if not lease.acquire(False):raise ValueError('该账号索引正在更新')
        state={'state':'building','processed':0,'started_at':tm._now()}
        def work():
            try:state.update(rebuild(name,reset=reset,progress=lambda n:state.update(processed=n)),state='done',updated_at=tm._now())
            except Exception as exc:state.update(state='error',message=str(exc))
            finally:lease.release()
        thread=threading.Thread(target=work,daemon=True);_runs[key]={'thread':thread,'state':state};thread.start()
    return dict(state)


def busy():return any(r['thread'].is_alive() for r in list(_runs.values()))


def building(entry):
    path=path_for(entry).with_suffix('.building.lock')
    return path.exists() and ProcessMutex(path).locked()


def shutdown():
    for run in list(_runs.values()):run['thread'].join(30)


def install(app):
    @app.get('/api/tg/index/{name}')
    def index_status(name:str):return status(name)
    @app.post('/api/tg/index/{name}')
    def index_build(name:str,payload:dict=Body(...)):return start(name,payload.get('rebuild') is True)
    @app.get('/api/tg/index/{name}/messages')
    def index_search(name:str,q:str='',dialog_id:int=0,date_from:str='',date_to:str='',cursor:str='',limit:int=60):
        return search(name,q=q,dialog_id=dialog_id,date_from=date_from,date_to=date_to,cursor=cursor,limit=limit)
    @app.get('/api/tg/index/{name}/messages/{dialog_id}/{message_id}')
    def index_detail(name:str,dialog_id:int,message_id:int):return detail(name,dialog_id,message_id)
    @app.get('/api/tg/index/{name}/dialogs')
    def index_dialogs(name:str):
        with connect(iso.lookup(name)) as db:
            return [dict(r) for r in db.execute('SELECT dialog_id,MAX(dialog_name) name,COUNT(*) messages FROM messages GROUP BY dialog_id ORDER BY name LIMIT 2000')]
