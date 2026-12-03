"""Production process supervisor plus synthetic per-process Telegram transport."""
from pathlib import Path
import os,sys
from types import SimpleNamespace
root=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(root/'modules/telegram-forensics/engine'),str(root/'modules/telegram-forensics/tests'),str(root/'sdk/python_runtime')]
from service_host import run
from main import factory

def supervisor(data):
    app,close=factory(data)
    app.state.account_pool.command=lambda aid:[sys.executable,'-X','utf8',str(Path(__file__).resolve()),str(data),aid]
    return app,close

def child(runtime):
    data=Path(sys.argv[1]);aid=sys.argv[2]
    app,close=factory(data,account_id=aid)
    from apkfx import telegram_mgr as tm, tg_workspace as ws
    from test_tg_workspace import FakeTelegram
    fake=FakeTelegram();fake.add(2)
    async def me(): return SimpleNamespace(id=100)
    fake.get_me=me
    tm._telethon_client=lambda *a,**k:fake
    ws.memory_client=lambda name:fake
    return app,close

run(child if len(sys.argv)==3 else supervisor,'telegram.forensics',str(root/'modules/telegram-forensics/ui'))
