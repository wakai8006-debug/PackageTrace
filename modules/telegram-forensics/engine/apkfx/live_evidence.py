"""Read-only evidence correspondence; explicit, bounded selection capture."""
from pathlib import Path
import secrets
import time

from fastapi import Body, HTTPException
from . import telegram_mgr as tm, account_isolation as iso, tg_quality as quality


def correspondence(name, dialog_id, messages):
    entry = iso.lookup(name)
    batches = tm.list_acquisitions(entry['name'])
    by_batch = {}
    for batch in batches:
        # The live endpoints are subject to the same archive path constraints
        # as offline reads, including legacy imports and relocated cases.
        for key in ('root','result','manifest'):
            if batch.get(key): iso.owned_file(entry, tm._resolve_archive_reference(batch[key]))
        if not batch.get('legacy'):
            expected = iso.root_for(entry)/'acquisitions'/tm._safe_component(batch['acquisition_id'])
            if Path(tm._resolve_archive_reference(batch['root'])).resolve()!=expected.resolve():
                raise ValueError('封存目录与批次编号不一致')
        by_batch[batch['acquisition_id']] = batch
    data = tm.acquisition_data(entry['name'],include_messages=False,dialog_id=dialog_id,include_group_members=False) if batches else {}
    saved = {int(m['id']):m for d in data.get('dialogs',[]) if int(d['id'])==dialog_id for m in d.get('messages',[])}
    statuses = {}
    for current in messages:
        old = saved.get(int(current['id']))
        if not old:
            statuses[current['id']] = {'state':'unsaved','sources':[],'media_state':'not_saved' if current.get('media') else 'none'}
            continue
        sources = []
        for source in old.get('sources',[]):
            batch = by_batch.get(source['acquisition_id'],{})
            manifest = batch.get('manifest')
            sealed = bool(manifest and Path(tm._resolve_archive_reference(manifest)).is_file())
            sources.append({'acquisition_id':source['acquisition_id'],'finished_at':source.get('finished_at'), 'sealed':sealed})
        media_state = 'none'
        if current.get('media'):
            media_state = 'not_saved'
            if quality.media_identity(current)==quality.media_identity(old) and old.get('media_file'):
                path = iso.owned_file(entry, tm._resolve_archive_reference(old['media_file']))
                if path.is_file() and path.stat().st_size==old.get('media_size'):
                    media_state = 'present_unverified'
        changed = quality.content_key(old)!=quality.content_key(current)
        state = 'changed' if changed else 'media_pending' if media_state=='not_saved' else 'sealed' if any(s['sealed'] for s in sources) else 'saved'
        statuses[current['id']] = {'state':state,'sources':sources,'media_state':media_state,
                                   'note':'封存标记表示清单存在；文件和签名需在批次核对中校验'}
    return statuses


async def preview_selection(name, payload):
    from .tg_workspace import account, connection
    entry = account(name)
    ids = payload.get('message_ids')
    if not isinstance(ids,list) or not 1<=len(ids)<=20: raise ValueError('请选择 1–20 条重点消息')
    ids = sorted(set(tm._bounded_int(v,1,lo=1,hi=10**12,field='message_id') for v in ids))
    did = tm._dialog_id_int(payload.get('dialog_id'))
    before = tm._bounded_int(payload.get('before'),3,lo=0,hi=10,field='before')
    after = tm._bounded_int(payload.get('after'),3,lo=0,hi=10,field='after')
    rows = {}; found = set()
    async with connection(name) as client:
        async for dialog in client.iter_dialogs(limit=None):
            if int(dialog.id)!=did: continue
            async for m in client.iter_messages(dialog.input_entity,ids=ids):
                if m is None or type(m).__name__=='MessageEmpty': continue
                found.add(int(m.id)); rows[int(m.id)] = tm._message_to_evidence(m)
            for mid in sorted(found):
                if before:
                    async for m in client.iter_messages(dialog.input_entity,offset_id=mid,limit=before):
                        if m is not None and type(m).__name__!='MessageEmpty': rows[int(m.id)] = tm._message_to_evidence(m)
                if after:
                    async for m in client.iter_messages(dialog.input_entity,min_id=mid,reverse=True,limit=after):
                        if m is not None and type(m).__name__!='MessageEmpty': rows[int(m.id)] = tm._message_to_evidence(m)
            break
        else: raise ValueError('当前账号没有找到该会话')
    if not found: raise ValueError('选定消息已无法取得，请刷新后重新选择')
    from .tg_workspace import selection
    opts = selection([did],{},bool(payload.get('media')))
    opts.update(review_mode='selected',message_ids={str(did):sorted(rows)},resume_from_cursor=False,update_cursors=False)
    opts['selected_context'] = {'focus_ids':ids,'before':before,'after':after}
    return {'account_id':entry['account_id'],'case_id':entry['case_id'],'dialog_id':did,
            'focus_ids':ids,'missing_ids':sorted(set(ids)-found),'count':len(rows),'before':before,'after':after,
            'media':bool(payload.get('media')),'selection':opts,
            'items':[{'id':mid,'text':str(rows[mid].get('text',''))[:240],'focus':mid in ids} for mid in sorted(rows)]}


def install(app, live_call):
    previews = {}  # No message text, credentials or preview tokens persisted.

    @app.post('/api/tg/live/{name}/selection-preview')
    async def preview(name:str, payload:dict=Body(...)):
        result = await live_call(name,lambda:preview_selection(name,payload))
        now = time.monotonic()
        for token in list(previews):
            if previews[token]['expires']<now: previews.pop(token,None)
        if len(previews)>=32: previews.pop(next(iter(previews)))
        token = secrets.token_urlsafe(32)
        previews[token] = {'expires':now+300,'account_id':result['account_id'],'selection':result.pop('selection')}
        return {**result,'token':token,'expires_seconds':300}

    @app.post('/api/tg/live/{name}/save-selection')
    async def save(name:str, payload:dict=Body(...)):
        entry = iso.lookup(name)
        token = str(payload.get('token',''))
        pending = previews.get(token)
        if not pending or pending['expires']<time.monotonic(): raise HTTPException(409,'保存范围已过期，请重新预览')
        if pending['account_id']!=entry['account_id']: raise HTTPException(403,'保存范围不属于当前案件账号')
        if app.state.tg_sync.status(name).get('state') in ('checking','downloading','waiting','stopping','retrying'):
            raise HTTPException(409,'请先暂停该案件账号的同步，再保存选定消息')
        job = tm.start_acquisition(entry['name'],pending['selection'])
        if job.get('duplicate_of'): raise HTTPException(409,'该案件账号已有采集任务，请完成或暂停后再保存')
        previews.pop(token,None)
        return job
