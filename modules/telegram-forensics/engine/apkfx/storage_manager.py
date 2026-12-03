"""Explicit storage operations. No evidence is treated as disposable cache."""
import os
from pathlib import Path
import shutil
import threading
import time
import uuid
from fastapi import Body, HTTPException
from fastapi.responses import JSONResponse
from . import telegram_mgr as tm, account_isolation as iso, storage_policy


def plain(path):
    p = Path(path).absolute()
    for part in (p,*p.parents):
        if part.is_symlink() or getattr(part,'is_junction',lambda:False)():
            raise ValueError('存储操作不接受符号链接或重定向目录')
    return p.resolve()


def inventory(root, hashes=False):
    root = plain(root)
    rows = []
    if not root.exists(): return rows
    for folder, dirs, files in os.walk(root, followlinks=False):
        for name in dirs+files: plain(Path(folder)/name)
        for name in files:
            p = Path(folder)/name
            row = {'path':p.relative_to(root).as_posix(), 'bytes':p.stat().st_size}
            if hashes: row['sha256'] = tm._sha256_file(str(p))
            rows.append(row)
    return sorted(rows, key=lambda r:r['path'])


def case_entry(cid):
    case = tm._case_registry().get(cid)
    if not case: raise ValueError('案件不存在')
    return case


def usage():
    cases = []
    accounts = tm.list_accounts()
    for cid, case in tm._case_registry().items():
        root = plain(case['root']); files = inventory(root)
        rows = []
        for acc in accounts:
            if acc['case_id'] != cid: continue
            prefix = 'accounts/'+acc['account_id']+'/'
            owned = [r for r in files if r['path'].startswith(prefix)]
            rows.append({'account_id':acc['account_id'],'display_name':acc['display_name'],
                         'bytes':sum(r['bytes'] for r in owned),'files':len(owned),
                         'policy':storage_policy.policy(iso.lookup(acc['account_id']))})
        cases.append({'case_id':cid,'title':case.get('title',cid),'root':str(root),
                      'bytes':sum(r['bytes'] for r in files),'files':len(files),
                      'free_bytes':shutil.disk_usage(root).free,'accounts':rows})
    cache = inventory(Path(tm.WORK)/'temporary-cache')
    receipts = [read_receipt(p) for p in (Path(tm.WORK)/'storage-migrations').glob('*.json')]
    return {'cases':cases, 'cache_bytes':sum(r['bytes'] for r in cache),'cache_files':len(cache),
            'migrations':[{'id':r['id'],'case_id':r['case_id'],'source':r['source'],'target':r['target'],
                           'at':r.get('at'),'cleaned':r.get('cleaned',False)} for r in receipts if r.get('committed')],
            'note':'按文件长度统计逻辑占用，硬链接可能重复计数；不等同于磁盘实际分配空间。'}


def destination(cid, raw):
    if not raw or not Path(raw).is_absolute(): raise ValueError('请输入新案件目录的完整绝对路径')
    target = plain(raw)
    if target.exists(): raise ValueError('目标目录已存在，请指定一个尚未创建的新文件夹，避免覆盖资料')
    if not target.parent.is_dir(): raise ValueError('目标上级文件夹不存在')
    roots = [Path(c['root']).absolute() for c in tm._case_registry().values()]
    roots += [Path(p).absolute() for c in tm._case_registry().values() for p in c.get('previous_roots',[])]
    roots += [Path(tm.WORK).resolve()]
    if any(target.is_relative_to(p) or p.is_relative_to(target) for p in roots):
        raise ValueError('迁移目标不能包含或位于现有案件、历史目录或模块工作目录中')
    return target


def preview(cid, raw):
    source = plain(case_entry(cid)['root']); target = destination(cid, raw)
    rows = inventory(source)
    size = sum(r['bytes'] for r in rows)
    free = shutil.disk_usage(target.parent).free
    return {'case_id':cid,'source':str(source),'target':str(target),'bytes':size,'files':len(rows),
            'free_bytes':free,'required_bytes':size+128*1024**2,'enough_space':free>=size+128*1024**2,
            'source_preserved':True}


def migrate(cid, raw, progress=lambda **kw:None):
    plan = preview(cid, raw)
    if not plan['enough_space']: raise ValueError('目标磁盘空间不足，需容纳完整副本及 128 MB 保留空间')
    source = Path(plan['source']); target = Path(plan['target'])
    rows = inventory(source, True)
    target.mkdir()
    for i, row in enumerate(rows):
        src = plain(source/row['path']); dst = plain(target/row['path'])
        dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src,dst)
        if tm._sha256_file(str(dst)) != row['sha256']: raise ValueError('复制后校验失败，原目录继续使用')
        progress(state='copying', done=i+1, total=len(rows))
    if inventory(source, True) != rows: raise ValueError('复制期间原目录发生变化，未切换存储位置')
    receipt = {**plan, 'id':uuid.uuid4().hex,'at':tm._now(),'committed':False,'inventory':rows}
    receipt_path=Path(tm.WORK)/'storage-migrations'/(receipt['id']+'.json')
    tm._write_json_atomic(str(receipt_path),receipt)
    # One atomic case-registry change commits relocation. Old account roots and
    # sealed relative references remain resolvable through this case's aliases.
    with tm._REGISTRY_LOCK:
        registry = tm._case_registry(); case = registry[cid]
        if Path(case['root']).resolve() != source: raise ValueError('案件目录已变更，请重新预览')
        case['previous_roots'] = list(dict.fromkeys([*case.get('previous_roots',[]), str(source)]))
        base = Path(tm.ACCOUNTS_DIR).resolve()
        if source.is_relative_to(base):
            case['reference_prefixes'] = list(dict.fromkeys([*case.get('reference_prefixes',[]), source.relative_to(base).as_posix()+'/']))
        case.update(root=str(target), save_path=str(target), custom_save_path=True, updated_at=tm._now())
        tm._save_case_registry(registry)
    receipt['committed']=True
    tm._write_json_atomic(str(receipt_path), receipt)
    return {k:v for k,v in receipt.items() if k!='inventory'}


def read_receipt(path):
    row=tm._read_json(str(path),{})
    case=tm._case_registry().get(row.get('case_id'),{})
    if row.get('source') in case.get('previous_roots',[]) and row.get('target') in [case.get('root'),*case.get('previous_roots',[])]:
        row['committed']=True
    return row


def clean_previous(receipt_id):
    if len(receipt_id)!=32 or any(c not in '0123456789abcdef' for c in receipt_id): raise ValueError('迁移编号无效')
    record_path = Path(tm.WORK)/'storage-migrations'/(receipt_id+'.json')
    receipt = read_receipt(record_path)
    if not receipt.get('committed') or receipt.get('cleaned'): raise ValueError('没有可清理的迁移副本')
    source = plain(receipt['source']); case = case_entry(receipt['case_id']); target = plain(case['root'])
    if str(source) not in case.get('previous_roots',[]) or source == target: raise ValueError('历史目录归属不一致')
    if any(source.is_relative_to(Path(c['root']).resolve()) or Path(c['root']).resolve().is_relative_to(source) for c in tm._case_registry().values()):
        raise ValueError('旧目录与当前使用中的案件目录重叠')
    if inventory(source,True) != receipt['inventory']: raise ValueError('旧目录已发生变化，不能自动清理；请人工核对')
    # Mutable state may legitimately have changed after migration. Evidence and
    # intake must still match every original byte before removing their copy.
    for row in receipt['inventory']:
        parts=Path(row['path']).parts
        mutable = len(parts)>=3 and parts[0]=='accounts' and (parts[2]=='state' or (len(parts)==3 and parts[2]=='account.json'))
        if not mutable:
            p=plain(target/row['path'])
            if not p.is_file() or tm._sha256_file(str(p)) != row['sha256']:
                raise ValueError('当前目录证据缺失或校验不符，旧目录保留')
    # Never shell-expand user paths. Every file and directory was checked above.
    for row in receipt['inventory']: plain(source/row['path']).unlink()
    for folder, _, _ in os.walk(source,topdown=False): plain(folder).rmdir()
    receipt.update(cleaned=True,cleaned_at=tm._now())
    tm._write_json_atomic(str(record_path),receipt)
    return {'cleaned':True,'logical_bytes':receipt['bytes']}


class StorageService:
    def __init__(self, app):
        self.app=app; self.guard=threading.Condition(); self.active=0; self.busy=False
        self.operation={'state':'idle'}

    def update(self, **values):
        with self.guard: self.operation.update(values)

    def run(self, fn):
        with self.guard:
            if self.busy: raise ValueError('另一项存储操作正在进行')
            self.busy=True
            deadline=time.monotonic()+20
            while self.active:
                self.guard.wait(.1)
                if time.monotonic()>deadline:
                    self.busy=False; raise ValueError('仍有请求在运行，请稍后重试')
        try:
            from . import message_index
            from . import folder_delivery
            if any(folder_delivery.busy(e) for e in tm._registry().values()):raise ValueError('请等待文件夹交付完成或取消交付')
            retention=getattr(self.app.state,'retention',None)
            if retention and retention.busy():raise ValueError('请先暂停持续留存，再进行存储变更')
            if any(message_index.building(e) for e in tm._registry().values()):raise ValueError('请等待本地索引更新完成')
            pool=getattr(self.app.state,'account_pool',None)
            manager=self.app.state.tg_sync
            if (pool.busy() if pool else any(r['thread'].is_alive() for r in manager.runs.values()) or any(j.get('status') in ('running','queued') for j in tm.job_list())):
                raise ValueError('请先暂停所有采集与增量同步，再进行存储变更')
            if pool:
                for aid in list(pool.workers):
                    with pool.gate(aid): pool._stop(pool.workers.pop(aid))
            return fn()
        finally:
            with self.guard: self.busy=False; self.guard.notify_all()


def install(app):
    service=StorageService(app); app.state.storage_service=service

    @app.middleware('http')
    async def maintenance(request, call_next):
        tracked=request.url.path.startswith('/api/tg/') or request.url.path in ('/api/local/storage','/api/local/connection')
        if tracked:
            with service.guard:
                if service.busy: return JSONResponse({'detail':'存储维护中，请等待完成后继续'},status_code=409)
                service.active+=1
        try: return await call_next(request)
        finally:
            if tracked:
                with service.guard: service.active-=1; service.guard.notify_all()

    @app.get('/api/local/storage')
    def storage(): return usage()

    @app.get('/api/local/storage/operation')
    def operation():
        with service.guard: return dict(service.operation)

    @app.post('/api/local/storage/open')
    def open_folder(payload:dict=Body(...)):
        if payload.get('account_id'): root=iso.root_for(iso.lookup(payload['account_id']))
        else: root=Path(case_entry(payload.get('case_id'))['root'])
        root=plain(root)
        if not root.is_dir(): raise ValueError('存储文件夹不存在')
        os.startfile(str(root))
        return {'opened':True,'path':str(root)}

    @app.put('/api/local/storage/policy/{ref}')
    def save_policy(ref:str,payload:dict=Body(...)):
        return service.run(lambda:storage_policy.save(iso.lookup(ref),payload))

    @app.post('/api/local/storage/migrate/preview')
    def migration_preview(payload:dict=Body(...)): return preview(payload.get('case_id'), payload.get('target'))

    @app.post('/api/local/storage/migrate')
    def migration(payload:dict=Body(...)):
        if payload.get('confirm') is not True: raise ValueError('请先预览并确认目标目录')
        with service.guard:
            if service.operation.get('state') in ('starting','copying'): raise HTTPException(409,'迁移正在进行')
            service.operation={'state':'starting','done':0,'total':0}
        def work():
            try:
                result=service.run(lambda:migrate(payload.get('case_id'),payload.get('target'),service.update))
                service.update(state='done',result=result)
            except Exception as exc: service.update(state='error',message=str(exc))
        threading.Thread(target=work,daemon=True).start()
        return {'started':True}

    @app.post('/api/local/storage/clean-previous/{receipt_id}')
    def cleanup(receipt_id:str,payload:dict=Body(...)):
        if payload.get('confirm') is not True: raise ValueError('需确认清理已校验的旧副本')
        return service.run(lambda:clean_previous(receipt_id))

    @app.post('/api/local/storage/clean-cache')
    def clean_cache(payload:dict=Body(...)):
        if payload.get('confirm') is not True: raise ValueError('需确认清理临时缓存')
        def clean():
            root=plain(Path(tm.WORK)/'temporary-cache'); rows=inventory(root)
            for row in rows: plain(root/row['path']).unlink()
            return {'files':len(rows),'bytes':sum(r['bytes'] for r in rows)}
        return service.run(clean)
