"""One authenticated loopback worker per account; no automatic request replay."""
import asyncio
import json
import os
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import threading

import httpx
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from . import telegram_mgr as tm, account_isolation as iso


def state_path(entry):
    return iso.root_for(entry) / 'state' / 'tg-sync.json'


class AccountProcesses:
    def __init__(self, root):
        self.root = Path(root)
        self.workers = {}
        self.gates = {}
        self.lock = threading.RLock()
        self.closing = False

    def gate(self, aid):
        with self.lock: return self.gates.setdefault(aid, threading.RLock())

    def command(self, aid):
        command=[sys.executable]
        if not getattr(sys,'frozen',False): command += ['-X','utf8',str(Path(__file__).resolve().parents[1]/'main.py')]
        return command+['--account-worker',str(self.root),aid]

    def snapshot(self, ref):
        entry = iso.lookup(ref); aid = entry['account_id']
        with self.gate(aid):
            worker = self.workers.get(aid)
            alive = bool(worker and worker['process'].poll() is None)
            rows = tm._read_json(str(state_path(entry)), {})
            if not rows: rows = tm._read_json(str(self.root/'tg-sync.json'), {})
            sync = rows.get(aid) or rows.get(entry['name']) or {'state':'idle','dialog_ids':[],'checkpoints':{}}
            sync = dict(sync)
            if not alive and sync.get('state') in ('checking','downloading','waiting','stopping','retrying'):
                sync.update(state='paused',message='账号进程已停止，保存位置保留；请手动继续')
            runtime = {'state':'running' if alive else ('stopped' if not worker or worker.get('stopped') else 'crashed'),
                       'pid':worker['process'].pid if alive else None, 'isolated':True}
            return {'runtime':runtime,'sync':sync}

    def ensure(self, ref):
        entry = iso.lookup(ref); aid = entry['account_id']; iso.root_for(entry)
        with self.gate(aid):
            if self.closing: raise HTTPException(503,'程序正在退出')
            current = self.workers.get(aid)
            if current and current['process'].poll() is None: return current
            if current: self._stop(current)
            token = secrets.token_urlsafe(40)
            runtime_root = self.root/'runtime'/'accounts'/aid
            if runtime_root.resolve() != runtime_root.absolute(): raise ValueError('账号运行目录不能重定向')
            command = self.command(aid)
            env = os.environ.copy()
            if not getattr(sys,'frozen',False): env['PYTHONPATH']=os.pathsep.join(sys.path)
            if getattr(sys,'frozen',False): env['PYINSTALLER_RESET_ENVIRONMENT']='1'
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding='utf-8', env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            worker = {'process':process,'token':token,'origin':'','stopped':False}
            self.workers[aid]=worker
            ready = queue.Queue()
            def read():
                try: ready.put(process.stdout.readline())
                except Exception: ready.put('')
            threading.Thread(target=read,daemon=True).start()
            try:
                process.stdin.write(json.dumps({'token':token,'dataRoot':str(runtime_root)})+'\n'); process.stdin.flush()
                line = ready.get(timeout=30)
                data = json.loads(line)
                origin = data.get('origin','')
                from urllib.parse import urlparse
                parsed = urlparse(origin)
                if parsed.scheme!='http' or parsed.hostname!='127.0.0.1' or not parsed.port:
                    raise ValueError('账号进程返回无效地址')
                worker['origin']=origin
                return worker
            except Exception as exc:
                self._stop(worker)
                raise HTTPException(503,'账号进程启动失败，其他账号不受影响；可在账号中心重试') from exc

    def _stop(self, worker):
        process=worker['process']; worker['stopped']=True
        if process.stdin and not process.stdin.closed:
            try: process.stdin.close()
            except OSError: pass
        try: process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(timeout=5)
        if process.stdout: process.stdout.close()

    def restart(self, ref):
        entry=iso.lookup(ref); aid=entry['account_id']
        with self.gate(aid):
            previous_pid=self.workers[aid]['process'].pid if aid in self.workers else None
            if aid in self.workers: self._stop(self.workers[aid])
            worker=self.ensure(aid)
            iso.record_event(entry,'account_process_restarted',previous_pid=previous_pid,pid=worker['process'].pid)
        return self.snapshot(aid)

    def status(self, name): return self.snapshot(name)['sync']

    def busy(self):
        return any(self.status(e['account_id']).get('state') in ('checking','downloading','waiting','stopping','retrying')
                   or any(j.get('status') in ('queued','running') for j in self.jobs(e['account_id']))
                   for e in tm._registry().values())

    def jobs(self, ref=None):
        aid=iso.lookup(ref)['account_id'] if ref else None
        result=[]
        for p in Path(tm._JOB_DIR).glob('*.json'):
            row=tm._read_json(str(p),{})
            if not row or (aid and row.get('account_id')!=aid): continue
            worker=self.workers.get(row.get('account_id'))
            if row.get('status') in ('queued','running') and not (worker and worker['process'].poll() is None):
                row={**row,'status':'error','phase':'interrupted','error':'账号进程中断，已封存内容保留；请从保存位置继续'}
            result.append(row)
        return sorted(result,key=lambda r:r.get('created_at',''),reverse=True)

    async def forward(self, request, ref):
        worker=await asyncio.to_thread(self.ensure,ref)
        headers={k:v for k,v in request.headers.items() if k.lower() in ('content-type','content-length','range','if-range','x-tg-case-id','x-tg-account-id')}
        headers['X-PackageTrace-Token']=worker['token']
        client=httpx.AsyncClient(timeout=httpx.Timeout(180,connect=5),trust_env=False)
        url=worker['origin']+request.url.path+('?' + request.url.query if request.url.query else '')
        try:
            upstream=await client.send(client.build_request(request.method,url,headers=headers,content=request.stream()),stream=True)
        except Exception as exc:
            await client.aclose()
            raise HTTPException(503,'此账号进程无响应，请在账号中心检查或重启；请求未自动重放') from exc
        async def close():
            await upstream.aclose(); await client.aclose()
        return StreamingResponse(upstream.aiter_raw(),status_code=upstream.status_code,
            headers={k:v for k,v in upstream.headers.items() if k.lower() in ('content-type','content-length','content-disposition','content-range','accept-ranges')},background=BackgroundTask(close))

    def shutdown(self):
        with self.lock: self.closing=True; workers=list(self.workers.values())
        threads=[threading.Thread(target=self._stop,args=(w,),daemon=True) for w in workers]
        for thread in threads: thread.start()
        for thread in threads: thread.join(timeout=22)
