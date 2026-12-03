"""Observed collection coverage, immutable revisions and offline verification."""
import json
from pathlib import Path, PurePosixPath

from . import telegram_mgr as tm, account_isolation as iso, evidence_signing

VERSION='0.18.0-alpha.1'


def media_identity(row):
    detail=row.get('media_detail') or row.get('media_metadata') or {}
    if not isinstance(detail,dict): detail={}
    for kind in ('photo_id','document_id'):
        if detail.get(kind) is not None: return [row.get('media'),kind,str(detail[kind])]
    # Stable Telegram media IDs, never transient file references/access hashes.
    for kind in ('photo','document'):
        obj=detail.get(kind)
        if isinstance(obj,dict) and obj.get('id') is not None: return [row.get('media'),kind,str(obj['id'])]
    return [row.get('media'),detail.get('id'),row.get('media_type')]


def content_key(row):
    return json.dumps([row.get('text',''),row.get('edit_date',''),row.get('sender_id'),
                       media_identity(row),row.get('service_action_type'),row.get('service_action')],sort_keys=True,ensure_ascii=False)


def quality(entry, out):
    sel=out.get('selection',{}); requested=set(sel.get('dialog_ids') or [])
    seen={int(d['id']) for d in out.get('dialogs',[])}
    errors=out.get('errors') or []
    rows=[]; observations=[]
    prior={}
    if sel.get('review_mode') in ('history','media_retry','selected'):
        try: prior={int(d['id']):{int(m['id']):m for m in d.get('messages',[])} for d in tm.acquisition_data(entry['name']).get('dialogs',[])}
        except FileNotFoundError: pass
    for d in out.get('dialogs',[]):
        did=int(d['id']); messages=d.get('messages',[]); ids=[int(m['id']) for m in messages]
        traversal=d.get('traversal') or {}
        failures=[{'message_id':m['id'],'reason':m['media_error']} for m in messages if m.get('media_error')]
        limited=bool(sel.get('msg_limit') and traversal.get('received',len(ids))>=sel['msg_limit'] and not traversal.get('range_exhausted'))
        row={'dialog_id':did,'name':d.get('name'),'messages':len(ids),'first_id':min(ids,default=None),
             'last_id':max(ids,default=None),'traversal':traversal,'limited':limited,
             'media_saved':sum(bool(m.get('media_file')) for m in messages),
             'media_not_saved':sum(bool(m.get('media')) and not m.get('media_file') for m in messages),
             'media_policy_excluded':sum(m.get('media_skipped')=='excluded_by_storage_policy' for m in messages),
             'media_failures':failures,
             'errors':[e for e in errors if e.get('dialog_id')==did]}
        rows.append(row)
        old=prior.get(did,{})
        if sel.get('review_mode'):
            for m in messages:
                before=old.get(int(m['id']))
                kind='newly_observed' if not before else 'edited' if content_key(before)!=content_key(m) else 'media_recovered' if m.get('media_file') and needs_media(entry,before) else ''
                if kind: observations.append({'dialog_id':did,'message_id':m['id'],'kind':kind,
                    'before_text':before.get('text','') if before else None,'after_text':m.get('text',''),
                    'previous_sources':(before or {}).get('sources',[]),'observed_at':out.get('finished_at')})
            # Compare only IDs already in evidence and actually traversed. Gaps
            # in numeric IDs do not prove a message ever existed in this dialog.
            if sel.get('review_mode')=='history' and not row['errors'] and traversal.get('successful'):
                lower=traversal.get('min_id',0)
                upper=traversal.get('max_id',0) if traversal.get('range_exhausted') else max(ids,default=lower)
                if upper is None: upper=max(ids,default=lower)
                for mid,m in old.items():
                    if lower<mid<=upper and mid not in ids:
                        observations.append({'dialog_id':did,'message_id':mid,'kind':'not_returned',
                          'before_text':m.get('text',''),'previous_sources':m.get('sources',[]),
                          'observed_at':out.get('finished_at'), 'note':'当前账号本次遍历未返回；原因未确定，原记录保留'})
            if sel.get('review_mode') in ('media_retry','selected') and not row['errors'] and traversal.get('successful'):
                for mid in set(sel.get('message_ids',{}).get(str(did),[]))-set(ids):
                    observations.append({'dialog_id':did,'message_id':mid,'kind':'not_returned','observed_at':out.get('finished_at'),
                                         'note':'指定消息本次未返回；可能已变化或当前不可访问，原始记录保留'})
    incomplete=bool(errors or requested-seen or out.get('status')!='done' or any(r['media_failures'] for r in rows) or any(o['kind']=='not_returned' for o in observations))
    limited=any(r['limited'] for r in rows) or bool(sel.get('dialog_limit') and len(seen)>=sel['dialog_limit'])
    return {'schema_version':1,'tool_version':VERSION,'observed_at':out.get('finished_at'),
        'task_status':out.get('status'),'assessment':'needs_review' if incomplete else 'limited' if limited else 'requested_scope_finished',
        'requested_dialog_ids':sorted(requested),'unreturned_dialog_ids':sorted(requested-seen),
        'dialogs':rows,'errors':errors,'observations':observations,'storage_policy':sel.get('storage_policy'),
        'note':'仅描述本次账号权限、筛选条件与遍历范围内的观察，不证明远端历史完整；未返回不等同于撤回。'}


def batch_root(name, acquisition_id):
    entry=iso.lookup(name); row=tm.acquisition_record(entry['name'],acquisition_id)
    if row.get('legacy'): raise ValueError('旧格式没有完整封存清单，无法进行本项校验')
    expected=iso.root_for(entry)/'acquisitions'/tm._safe_component(acquisition_id)
    actual=iso.owned_file(entry,tm._resolve_archive_reference(row['root']))
    if actual!=expected.resolve(): raise ValueError('批次目录归属不一致')
    return actual


def needs_media(entry,message):
    if not message.get('media'): return False
    if not message.get('media_file'): return True
    try:
        path=iso.owned_file(entry,tm._resolve_archive_reference(message['media_file']))
        return not path.is_file() or tm._sha256_file(str(path))!=message.get('media_sha256')
    except (ValueError,OSError): return True


def incomplete_batches(name):
    root=iso.root_for(iso.lookup(name))/'acquisitions'
    rows=[]
    if not root.exists(): return rows
    for path in root.iterdir():
        if path.is_dir() and path.resolve()==path.absolute() and (path/'request.json').is_file() and not (path/'manifest.json').is_file():
            rows.append({'acquisition_id':path.name,'status':'unsealed','note':'缺少封存清单，可能仍在采集或曾被中断；保留原目录，不作为完整批次。'})
    return rows


def safe_file(root, relative):
    rel=PurePosixPath(str(relative).replace('\\','/'))
    if rel.is_absolute() or '..' in rel.parts or not rel.parts or ':' in str(rel): raise ValueError('清单文件路径越界')
    target=root.joinpath(*rel.parts)
    if not target.resolve().is_relative_to(root.resolve()): raise ValueError('清单文件指向封存目录之外')
    return target


def verify(name, acquisition_id):
    root=batch_root(name,acquisition_id)
    manifest_path=safe_file(root,'manifest.json'); signature=safe_file(root,'signature.json')
    check=evidence_signing.verify_file(str(manifest_path),str(signature))
    problems=list(check['errors']); checked=0; manifest={}
    try:
        manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
        entry=iso.lookup(name); owner=manifest.get('account') or {}
        if owner.get('account_id')!=entry['account_id'] or owner.get('case_id')!=entry['case_id'] or manifest.get('acquisition_id')!=acquisition_id:
            problems.append('清单的账号、案件或批次编号不匹配')
        files=manifest.get('files')
        if not isinstance(files,dict) or not {'request.json','result.json','progress.json','view.md','view.html'}<=set(files):
            raise ValueError('清单缺少必要证据文件')
        for rel,digest in files.items():
            try:
                path=safe_file(root,rel)
                if not path.is_file(): problems.append(f'文件缺失：{rel}'); continue
                checked+=1
                if tm._sha256_file(str(path))!=digest: problems.append(f'文件哈希不符：{rel}')
            except (OSError,ValueError) as exc: problems.append(f'{rel}：{exc}')
    except (OSError,ValueError) as exc: problems.append(str(exc))
    return {'valid':not problems,'checked_files':checked,'errors':problems,'acquisition_id':acquisition_id,
            'checked_at':tm._now(),'public_key_sha256':check.get('public_key_sha256',''),
            'note':'按本机固定公钥验证签名及文件一致性；不证明远端内容真实或采集完整。'}


def report(name, acquisition_id):
    root=batch_root(name,acquisition_id)
    path=safe_file(root,'quality.json')
    if path.is_file(): return tm._read_json(str(path),{})
    return {'assessment':'legacy_unassessed','dialogs':[],'observations':[],'note':'此旧批次未生成范围核对报告；可以校验已有清单，或另建复查批次。'}


def install(app):
    @app.get('/api/tg/accounts/{name}/incomplete-batches')
    def incomplete(name:str): return incomplete_batches(name)

    @app.get('/api/tg/accounts/{name}/quality/{acquisition_id}')
    def batch_report(name:str,acquisition_id:str): return report(name,acquisition_id)

    @app.post('/api/tg/accounts/{name}/quality/{acquisition_id}/verify')
    def batch_verify(name:str,acquisition_id:str): return verify(name,acquisition_id)
