"""Two isolated synthetic accounts; never connects to Telegram."""
from pathlib import Path
import sys
import os
import asyncio
import threading
from types import SimpleNamespace
root=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(root/'modules/telegram-forensics/engine'),str(root/'modules/telegram-forensics/tests'),str(root/'sdk/python_runtime')]
from service_host import run

def factory(data):
    os.environ['PACKAGETRACE_TG_DATA']=str(data)
    import main
    app,shutdown=main.factory(data, isolated=False)
    from apkfx import telegram_mgr as tm, account_isolation as iso
    from apkfx.tg_workspace import selection
    from test_tg_workspace import FakeTelegram
    tm.create_case('case-A','测试案件 A');tm.create_case('case-B','测试案件 B')
    a=iso.create_account('case-A','同名账号');b=iso.create_account('case-B','同名账号')
    fakes={}
    for row,prefix,uid in ((a,'A 专属记录',100),(b,'B 专属记录',200)):
        aid=row['account_id'];entry=iso.lookup(aid)
        tm.import_authkey(aid,2,(b'A' if uid==100 else b'B')*256)
        iso.bind_identity(entry,SimpleNamespace(id=uid))
        fake=FakeTelegram();fake.add(3,media=True)
        for m in fake.messages:m.message=f'{prefix} {m.id}'
        async def me(uid=uid):return SimpleNamespace(id=uid)
        fake.get_me=me;fakes[aid]=fake
    tm._telethon_client=lambda entry,**kw:fakes[iso.identity_id(entry)]
    opened=[]
    os.startfile=lambda path:opened.append(str(path))
    @app.get('/fixture/opened')
    def opened_paths():return opened
    for row in (a,b):asyncio.run(tm._acquire(row['account_id'],selection([22],{},True),'seed',threading.Event()))
    slow={'on':False}
    @app.middleware('http')
    async def delayed(request,call_next):
        if slow['on'] and request.url.path.startswith('/api/tg/data/'+a['account_id']):
            await asyncio.sleep(1.2)
        return await call_next(request)
    @app.post('/fixture/delay')
    def delay():slow['on']=True;return {'ok':True}
    @app.get('/fixture/ids')
    def ids():return {'a':a['account_id'],'b':b['account_id']}
    return app,shutdown

run(factory,'telegram.forensics',str(root/'modules/telegram-forensics/ui'))
