"""Per-module and per-session evidence storage. No device or network side effects."""
import base64
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager

def utc(): return dt.datetime.now(dt.timezone.utc).isoformat()

def atomic_json(path, value):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.partial')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    try:
        # Windows readers and scanners can briefly deny replacement of an open file.
        for attempt in range(20):
            try: os.replace(temp,path);break
            except PermissionError:
                if attempt==19:raise
                time.sleep(.01*(attempt+1))
    finally:
        temp.unlink(missing_ok=True)

class Store:
    def __init__(self,root):
        self.root=Path(root).resolve(); self.root.mkdir(parents=True,exist_ok=True)
        self.sessions=self.root/'sessions'; self.sessions.mkdir(exist_ok=True)
        self.lock=threading.RLock()
    def folder(self,key):
        if not re.fullmatch(r'[a-f0-9]{32}',str(key)): raise ValueError('任务编号无效')
        path=(self.sessions/key).resolve()
        if path.parent!=self.sessions.resolve(): raise ValueError('任务目录越界')
        return path
    def get(self,key):
        with self.lock:
            for attempt in range(20):
                try:return json.loads((self.folder(key)/'session.json').read_text('utf-8'))
                except PermissionError:
                    if attempt==19:raise
                    time.sleep(.01*(attempt+1))
    def save(self,key,**updates):
        with self.lock:
            data=self.get(key);data.update(updates);data['updatedAt']=utc()
            atomic_json(self.folder(key)/'session.json',data);return data
    def list(self):
        result=[]
        for file in self.sessions.glob('*/session.json'):
            try: result.append(self.get(file.parent.name))
            except (ValueError,OSError):continue
        return sorted(result,key=lambda x:x['createdAt'],reverse=True)
    def create(self,kind,config):
        key=uuid.uuid4().hex; folder=self.folder(key)
        for sub in ['originals','derived','exports']: (folder/sub).mkdir(parents=True,exist_ok=True)
        data={'id':key,'kind':kind,'name':str(config.get('name') or '未命名采集')[:120],
              'case':str(config.get('case',''))[:120],'createdAt':utc(),'updatedAt':utc(),
              'state':'starting','count':0,'bytes':0,'error':'','config':config}
        atomic_json(folder/'session.json',data)
        with self.db(key) as db:
            db.executescript('''CREATE TABLE records(id INTEGER PRIMARY KEY AUTOINCREMENT,time TEXT,type TEXT,summary TEXT,data TEXT,excluded INTEGER NOT NULL DEFAULT 0);
                CREATE INDEX record_time ON records(time);
                CREATE TABLE audit(id INTEGER PRIMARY KEY,time TEXT,action TEXT,data TEXT);''')
        self.audit(key,'session.create',{'kind':kind,'configuration':config})
        return data
    @contextmanager
    def db(self,key):
        conn=sqlite3.connect(self.folder(key)/'index.sqlite',timeout=15)
        conn.row_factory=sqlite3.Row;conn.execute('PRAGMA journal_mode=WAL')
        try:
            with conn:yield conn
        finally:conn.close()
    def audit(self,key,action,data):
        with self.db(key) as db: db.execute('INSERT INTO audit(time,action,data) VALUES(?,?,?)',(utc(),action,json.dumps(data,ensure_ascii=False)))
    def append(self,key,record,body=None):
        # Use SQLite as an append-only event ledger; exclusions never change original data.
        record=dict(record); record.setdefault('time',utc())
        if body is not None:
            body=bytes(body);digest=hashlib.sha256(body).hexdigest()
            file=self.folder(key)/'originals'/f'{digest}.bin'
            if not file.exists():
                temp=file.with_suffix('.'+uuid.uuid4().hex+'.partial');temp.write_bytes(body);os.replace(temp,file)
            record['bodyFile']=file.relative_to(self.folder(key)).as_posix()
            record['bodySha256']=digest;record['bodyLength']=len(body)
        with self.db(key) as db:
            cur=db.execute('INSERT INTO records(time,type,summary,data) VALUES(?,?,?,?)',
                (record['time'],record.get('type','event'),str(record.get('summary',''))[:4000],json.dumps(record,ensure_ascii=False)))
            return cur.lastrowid
    def records(self,key,query='',offset=0,limit=100,include_excluded=False,**filters):
        from record_view import page
        return page(self,key,query,offset,limit,include_excluded,**filters)
    def record(self,key,record_id):
        self.get(key)
        with self.db(key) as db:row=db.execute('SELECT * FROM records WHERE id=?',(int(record_id),)).fetchone()
        if row is None:raise FileNotFoundError()
        result=dict(row);result['data']=json.loads(result['data']);return result
    def exclude(self,key,ids):
        ids=[int(i) for i in ids]
        if len(ids)>1000:raise ValueError('单次最多处理 1000 条记录')
        with self.db(key) as db:
            db.executemany('UPDATE records SET excluded=1 WHERE id=?',[(i,) for i in ids])
        self.audit(key,'view.exclude',{'ids':ids});return {'excluded':len(ids),'originalsPreserved':True}
    def restore_view(self,key):
        self.get(key)
        with self.db(key) as db:db.execute('UPDATE records SET excluded=0')
        self.audit(key,'view.restore',{});return {'restored':True}
    def clear_view(self,key):
        self.get(key)
        with self.db(key) as db:
            last=db.execute('SELECT coalesce(max(id),0) FROM records').fetchone()[0]
            count=db.execute('UPDATE records SET excluded=1 WHERE id<=? AND excluded=0',(last,)).rowcount
        self.audit(key,'view.clear',{'throughId':last,'count':count})
        return {'excluded':count,'throughId':last,'originalsPreserved':True}
    def url_tree(self,key):
        from urllib.parse import urlsplit
        self.get(key);result={}
        with self.db(key) as db:
            for row in db.execute("SELECT json_extract(data,'$.har.request.url') AS url,count(*) AS count FROM records WHERE excluded=0 AND type='http' GROUP BY url ORDER BY url LIMIT 2001"):
                if not row['url']:continue
                url=urlsplit(row['url']);host=url.netloc or '(无主机)'
                result.setdefault(host,[]).append({'url':row['url'],'path':url.path or '/','count':row['count']})
        return {'groups':[{'host':host,'urls':urls[:2000],'count':sum(v['count'] for v in urls)} for host,urls in result.items()],'limit':2000}
    def groups(self,key):
        from record_view import source_group
        self.get(key);groups={}
        with self.db(key) as db:
            for row in db.execute('SELECT type,data FROM records WHERE excluded=0'):
                group=source_group(row['data'])
                groups[group]=groups.get(group,0)+1
        return [{'group':k,'count':v} for k,v in sorted(groups.items(),key=lambda x:-x[1])[:100]]
    def delete(self,key,confirmation):
        import shutil
        if confirmation!=key:raise ValueError('请确认任务编号')
        data=self.get(key)
        if data['state'] in ('starting','running','stopping'):raise ValueError('请先结束采集')
        folder=self.folder(key).resolve()
        if folder.parent!=self.sessions.resolve():raise ValueError('目录越界')
        # A module-level tombstone survives deletion of the task itself.
        tombstone=self.root/'deleted'/f'{key}.json';atomic_json(tombstone,{'id':key,'name':data['name'],'deletedAt':utc()})
        shutil.rmtree(folder);return {'deleted':key}
    def file(self,key,relative):
        folder=self.folder(key); path=(folder/relative).resolve()
        if not path.is_relative_to(folder) or path==folder or not path.is_file():raise ValueError('文件不存在或路径越界')
        return path
    def manifest(self,key):
        folder=self.folder(key);items=[]
        # Stable record snapshot lets the manifest cover events as well as binary payloads.
        if self.get(key)['state'] not in ('starting','running','stopping'):
            with self.db(key) as db,(folder/'originals'/'events.jsonl').open('w',encoding='utf-8') as out:
                for row in db.execute('SELECT id,time,type,summary,data FROM records ORDER BY id'):
                    item=dict(row);item['data']=json.loads(item['data']);out.write(json.dumps(item,ensure_ascii=False)+'\n')
        for p in sorted((folder/'originals').rglob('*')):
            if p.is_file():
                with p.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
                items.append({'path':p.relative_to(folder).as_posix(),'size':p.stat().st_size,'sha256':digest})
        value={'session':key,'createdAt':utc(),'files':items,'meaning':'保存文件完整性校验；不代表远端内容真实性或完整采集。'}
        atomic_json(folder/'manifest.json',value);return value
    def export_json(self,key):
        folder=self.folder(key);path=folder/'exports'/'capture.jsonl'
        with self.db(key) as db, path.open('w',encoding='utf-8') as out:
            for row in db.execute('SELECT id,time,type,summary,data,excluded FROM records ORDER BY id'):
                v=dict(row);v['data']=json.loads(v['data']);out.write(json.dumps(v,ensure_ascii=False)+'\n')
        self.audit(key,'export.jsonl',{'path':str(path.relative_to(folder))});return path
    def export_array(self,key):
        path=self.folder(key)/'exports'/'capture.json'
        with self.db(key) as db,path.open('w',encoding='utf-8') as out:
            out.write('[');first=True
            for row in db.execute('SELECT id,time,type,data,excluded FROM records ORDER BY id'):
                value=dict(row);value['data']=json.loads(value['data'])
                out.write(('' if first else ',')+json.dumps(value,ensure_ascii=False));first=False
            out.write(']')
        self.audit(key,'export.json',{'originalsIncluded':True});return path
    def export_har(self,key):
        entries=[]
        with self.db(key) as db:
            for row in db.execute("SELECT data FROM records WHERE type='http' ORDER BY id"):
                data=json.loads(row['data'])
                if 'har' in data:entries.append(data['har'])
        if not entries:raise ValueError('本任务尚无可导出的 HTTP 记录；原始包或诊断日志请导出对应格式。')
        path=self.folder(key)/'exports'/'capture.har'
        atomic_json(path,{'log':{'version':'1.2','creator':{'name':'PackageTrace Network','version':'0.1.0'},'entries':entries}})
        self.audit(key,'export.har',{'entries':len(entries)});return path
