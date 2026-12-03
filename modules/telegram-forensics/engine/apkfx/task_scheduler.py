"""Cross-process, cancellation-aware FIFO for background Telegram connections.

Tickets contain scope and scheduling metadata only. An OS lease proves ticket
liveness; crashed workers cannot reserve an identity or a concurrency slot.
Interactive browsing continues to use the same identity connection mutex.
"""
import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
import uuid

from . import telegram_mgr as tm, account_isolation as iso
from .process_lock import ProcessMutex, ProcessRLock

_guard = ProcessRLock(lambda: root()/'registry.lock')
_held = ContextVar('tg_scheduled_identity', default='')


def root(): return Path(tm.WORK).resolve()/'scheduler'


def owns(entry): return _held.get() == iso.identity_id(entry)


def config():
    value = tm._read_json(str(root()/'config.json'), {})
    return {'parallel': tm._bounded_int(value.get('parallel'), 2, lo=1, hi=4, field='parallel')}


def configure(value):
    count = tm._bounded_int(value.get('parallel'), 2, lo=1, hi=4, field='parallel')
    with _guard: tm._write_json_atomic(str(root()/'config.json'), {'parallel':count})
    return {'parallel':count}


def _live_rows():
    rows = tm._read_json(str(root()/'queue.json'), [])
    live = []
    for row in rows:
        ticket = str(row.get('ticket',''))
        if len(ticket)!=32 or any(c not in '0123456789abcdef' for c in ticket): continue
        path = root()/(ticket+'.lock')
        if not path.is_file(): continue
        probe = ProcessMutex(path)
        if probe.acquire(False): probe.release()
        else: live.append(row)
    return live


def snapshot():
    if not (root()/'queue.json').exists(): return {'items':[], **config()}
    with _guard: return {'items':_live_rows(), **config()}


@asynccontextmanager
async def lease(entry, *, cancel=None, on_wait=None, job_id='', kind='acquisition'):
    if owns(entry):
        yield
        return
    ticket = uuid.uuid4().hex
    live_lock = ProcessMutex(root()/(ticket+'.lock'))
    gate = iso.lock_for(entry)
    acquired = False; token = None; last_reason = None
    live_lock.acquire()
    try:
        with _guard:
            rows = _live_rows()
            rows.append({'ticket':ticket,'identity_id':iso.identity_id(entry),
                         'account_id':entry['account_id'],'case_id':entry['case_id'],
                         'job_id':job_id,'kind':kind,'state':'queued','created_at':tm._now()})
            tm._write_json_atomic(str(root()/'queue.json'), rows)
        while not acquired:
            if cancel and cancel.is_set(): raise tm.AcquisitionCancelled('已暂停排队，未开始新的采集')
            iso.require_link(entry)
            if iso.identity_owner(iso.lookup(entry['account_id'])).get('status') == 'revoked':
                raise ValueError('账号凭据已移除，请重新授权')
            with _guard:
                rows = _live_rows()
                own = next(r for r in rows if r['ticket']==ticket)
                earlier = rows[:rows.index(own)]
                same = any(r['identity_id']==own['identity_id'] for r in earlier)
                full = sum(r['state']=='running' for r in rows) >= config()['parallel']
                reason = '等待同一登录身份的任务' if same else '等待可用并行名额' if full else '等待此登录身份的连接释放'
                if not same and not full:
                    acquired = gate.acquire(False)
                if acquired: own.update(state='running', started_at=tm._now(), reason='')
                else: own['reason']=reason
                # Persist only changes, not every polling tick.
                if acquired or last_reason != reason:
                    tm._write_json_atomic(str(root()/'queue.json'), rows)
            if not acquired:
                if last_reason != reason and on_wait: on_wait(reason)
                last_reason = reason
                await asyncio.sleep(.15)
        if cancel and cancel.is_set(): raise tm.AcquisitionCancelled('已暂停任务')
        token = _held.set(iso.identity_id(entry))
        yield
    finally:
        if token is not None: _held.reset(token)
        if acquired: gate.release()
        # Release/remove even if queue persistence fails (e.g. full disk).
        try:
            with _guard:
                tm._write_json_atomic(str(root()/'queue.json'), [r for r in _live_rows() if r['ticket']!=ticket])
        finally:
            live_lock.release()
            try: (root()/(ticket+'.lock')).unlink()
            except OSError: pass
