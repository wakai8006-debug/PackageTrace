"""Task summaries and scoped controls; never resumes a crashed job implicitly."""
import shutil
from . import task_health, media_resume, storage_policy
from fastapi import Body, HTTPException
from . import telegram_mgr as tm, account_isolation as iso, task_scheduler as scheduler

ACTIVE = ('checking','downloading','waiting','stopping','retrying')


def install(app):
    @app.get('/api/tg/task-center')
    def center():
        pool = getattr(app.state,'account_pool',None)
        manager = app.state.tg_sync
        entries = {e['account_id']:e for e in tm._registry().values()}
        rows = pool.jobs() if pool else tm.list_jobs()
        syncs = []; storage = []; problems = []; retentions=[]; deliveries=[]
        for aid,entry in entries.items():
            try:
                row = manager.status(aid)
                row['health']=task_health.assess(row)
                if row.get('dialog_ids'): syncs.append({**row,'account_id':aid,'case_id':entry['case_id']})
                retention=getattr(app.state,'retention',None)
                if retention:
                    retained=retention.status(aid)
                    retained['health']=task_health.assess(retained)
                    if retained.get('dialog_ids'):retentions.append({**retained,'account_id':aid,'case_id':entry['case_id']})
                disk = shutil.disk_usage(iso.root_for(entry))
                reserve=storage_policy.policy(entry)['reserve_mb']*1024**2
                storage.append({'account_id':aid,'free_bytes':disk.free,'total_bytes':disk.total,'reserve_bytes':reserve,'low_space':disk.free<reserve,'resume':media_resume.summary(entry)})
                delivery=getattr(app.state,'delivery',None)
                if delivery:
                    result=delivery.status(aid)
                    if result.get('state')!='idle':deliveries.append(result)
            except (OSError,ValueError) as exc: problems.append({'account_id':aid,'message':str(exc)})
        jobs = []
        for job in rows:
            if job.get('account_id') not in entries: continue
            summary = {k:job.get(k) for k in ('job_id','account_id','case_id','status','phase','progress','error','error_type','wait_reason',
                'created_at','started_at','finished_at','acquisition_id','managed_by','retry_of','retry_job_id','cancel_requested')}
            out = (job.get('result') or {}).get('result') or {}
            summary['media_errors'] = out.get('media',{}).get('errors',0)
            summary['assessment'] = out.get('quality',{}).get('assessment')
            summary['mode'] = job.get('selection',{}).get('review_mode') or 'acquisition'
            summary['health']=task_health.assess(summary)
            jobs.append(summary)
        return {'jobs':sorted(jobs,key=lambda j:j.get('created_at') or '',reverse=True), 'syncs':syncs,'retentions':retentions,
                'scheduler':scheduler.snapshot(),'storage':storage,'problems':problems,'deliveries':deliveries,
                'accounts':[{'account_id':e['account_id'],'case_id':e['case_id'],
                             'display_name':e.get('display_name') or e.get('meta',{}).get('name') or e['name'],'identity_id':iso.identity_id(e)} for e in entries.values()]}

    @app.put('/api/tg/task-center/config')
    def configure(payload:dict=Body(...)): return scheduler.configure(payload)

    @app.post('/api/tg/tasks/{name}/{job_id}/pause')
    def pause(name:str,job_id:str):
        job = tm.get_job(job_id)
        if job.get('status') not in ('queued','running'): return job
        state = app.state.tg_sync.status(name)
        if job.get('managed_by')=='sync' or state.get('job_id')==job_id:
            return app.state.tg_sync.stop(name)
        return tm.cancel_acquisition(job_id)

    @app.post('/api/tg/tasks/{name}/{job_id}/retry')
    def retry(name:str,job_id:str):
        job = tm.get_job(job_id)
        if job.get('status') not in ('error','cancelled','done'): raise HTTPException(409,'请等待任务结束后重试')
        if job.get('managed_by')=='sync': raise HTTPException(409,'请使用对应同步任务的“继续”，以保留同步范围与断点')
        if app.state.tg_sync.status(name).get('state') in ACTIVE: raise HTTPException(409,'请先暂停当前账号同步')
        selection = job.get('selection')
        if not isinstance(selection,dict): raise ValueError('旧任务缺少原始范围，请重新选择采集范围')
        with tm._JOB_LOCK:
            next_job = tm.start_acquisition(name,selection)
            if not next_job.get('duplicate_of'):
                tm._update_job(next_job['job_id'],retry_of=job_id)
                # Historical job result and seals remain immutable; link only
                # the operational task metadata, including after a restart.
                if job_id in tm._JOBS: tm._update_job(job_id,retry_job_id=next_job['job_id'])
            return next_job

    @app.post('/api/tg/sync/{name}/resume')
    def resume(name:str):
        row = app.state.tg_sync.status(name)
        if not row.get('dialog_ids'): raise ValueError('尚无同步范围，请先选择会话')
        if row.get('state') in ACTIVE: raise HTTPException(409,'同步已在运行或等待中')
        return app.state.tg_sync.start(name,{k:row[k] for k in ('dialog_ids','interval','media','continuous','mode','retry_limit') if k in row})
