"""Actionable health hints from local operational state, without opening Telegram."""
import time
from . import telegram_mgr as tm


def assess(row, now=None):
    now=now or time.time();state=row.get('state') or row.get('status');error=str(row.get('error') or '')
    kind=str(row.get('error_type') or '')
    next_at=row.get('next_at') or 0
    last=tm._parse_epoch(row.get('last_checked_at') or row.get('last_saved_at'))
    updated=tm._parse_epoch(row.get('updated_at') or row.get('started_at'))
    result={'last_success_at':row.get('last_checked_at') or row.get('last_saved_at'),'last_failed_at':row.get('last_failed_at'), 'state':'ok','action':'','message':'当前没有检测到运行异常'}
    if row.get('needs_reset'):result.update(state='gap',action='retention',message='更新存在缺口，请核对事件并重新建立起点')
    elif state in ('error','retrying') and any(s in kind+error for s in ('AuthKey','SessionRevoked','Unauthorized','未授权','凭据','授权失效')):result.update(state='credentials',action='account',message='登录凭据不可用，请在此账号档案核验或重新授权')
    elif state in ('error','retrying') and any(s in kind+error for s in ('StoragePolicy','空间','No space','disk full')):result.update(state='storage',action='storage',message='空间或附件预算不足，调整此案件存储设置后继续')
    elif state=='retrying':result.update(state='waiting_retry',action='wait',message='正在等待网络重试或 Telegram 限流恢复',retry_after_seconds=max(0,int(next_at-now)))
    elif state in ('listening','waiting','checking') and ((next_at and now>next_at+max(90,3*row.get('interval',10))) or (state=='checking' and updated and now-updated>180)):
        result.update(state='stale',action='task',message='已超过预期检查时间，请核对当前连接、排队状态及账号进程')
    elif state=='error':result.update(state='error',action='task',message=error or row.get('message') or '任务异常，请核对后继续')
    elif row.get('media_errors',0)>0:result.update(state='attachments',action='data',message='存在未取得的附件，可在已下载数据中补齐附件')
    elif state in ('paused','cancelled','interrupted'):result.update(state='paused',action='task',message='任务已暂停，已有文件保留；需手动继续')
    if last:result['seconds_since_success']=max(0,int(now-last))
    return result
