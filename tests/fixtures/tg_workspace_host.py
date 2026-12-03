"""Isolated local fixture: no real accounts, credentials, or Telegram network."""
from pathlib import Path
import sys
import os
import hashlib
root=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(root/'modules/telegram-forensics/engine'),str(root/'modules/telegram-forensics/tests'),str(root/'sdk/python_runtime')]
from service_host import run

def factory(data):
    os.environ['PACKAGETRACE_TG_DATA']=str(data)
    import main
    app,shutdown=main.factory(data, isolated=False)
    from apkfx import telegram_mgr as tm
    from test_tg_workspace import FakeTelegram
    from telethon.tl import types,functions
    from datetime import datetime,timezone
    import copy
    import sqlite3
    class FakeUpdates(FakeTelegram):
        def __init__(self):super().__init__();self.pts=0;self.updates=[];self.gap=False
        def add(self,count,media=False):
            before=len(self.messages);super().add(count,media)
            for m in self.messages[before:]:
                self.pts+=1;self.updates.append(types.UpdateNewMessage(message=copy.deepcopy(m),pts=self.pts,pts_count=1))
        async def __call__(self,request):
            state=types.updates.State(pts=self.pts,qts=0,date=datetime.now(timezone.utc),seq=self.pts,unread_count=0)
            if isinstance(request,functions.updates.GetStateRequest):return state
            if isinstance(request,functions.updates.GetDifferenceRequest):
                if self.gap:self.gap=False;return types.updates.DifferenceTooLong(pts=self.pts+9999)
                return types.updates.Difference(new_messages=[],new_encrypted_messages=[],other_updates=[u for u in self.updates if u.pts>request.pts],chats=[],users=[],state=state)
            raise AssertionError(type(request).__name__)
    fake=FakeUpdates();fake.add(205,media=True)
    tm._telethon_client=lambda entry,**kw:fake
    entry=tm._account_entry_or_create('synthetic',case_id='SYNTHETIC-CASE')
    entry.update(verified=True,meta={'name':'合成测试账号'})
    tm._update_account('synthetic',entry)
    with sqlite3.connect(tm._account_paths(entry)['session']) as db:
        db.execute('CREATE TABLE sessions (dc_id INTEGER,server_address TEXT,port INTEGER,auth_key BLOB)')
        db.execute('INSERT INTO sessions VALUES (2,?,?,?)',('127.0.0.1',443,b'A'*256))
    db.close()
    @app.post('/fixture/add')
    def add():fake.add(3);return {'count':len(fake.messages)}
    @app.post('/fixture/edit')
    def edit():
        fake.messages[0].message='历史内容已修改'
        fake.messages=[m for m in fake.messages if m.id!=2]
        return {'ok':True}
    @app.post('/fixture/edit-latest')
    def edit_latest():fake.messages[-1].message='最新消息已修改';return {'ok':True}
    @app.post('/fixture/retention-event')
    def retention_event(kind:str='new'):
        if kind=='new':fake.add(1)
        elif kind=='edit':
            fake.pts+=1;fake.messages[-1].message='编辑后的收款信息'
            fake.updates.append(types.UpdateEditMessage(message=copy.deepcopy(fake.messages[-1]),pts=fake.pts,pts_count=1))
        elif kind=='delete':
            fake.pts+=1;fake.updates.append(types.UpdateDeleteMessages(messages=[fake.messages[-1].id],pts=fake.pts,pts_count=1));fake.messages.pop()
        elif kind=='gap':fake.gap=True
        for aid,row in app.state.retention.active.items():
            if row['state']=='listening':app.state.retention.update(aid,next_at=0)
        return {'pts':fake.pts}
    from apkfx import account_isolation as iso
    gate=iso.lock_for(entry);held=False
    @app.post('/fixture/hold-identity')
    def hold_identity(value:bool=True):
        nonlocal held
        if value and not held: held=gate.acquire(False)
        elif not value and held: gate.release();held=False
        return {'held':held}
    @app.get('/fixture/files')
    def files():
        result={}
        for p in data.rglob('*'):
            if not p.is_file() or p.name.endswith(('.lock','.tmp','-journal','-wal','-shm')):continue
            try:result[str(p.relative_to(data))]=hashlib.sha256(p.read_bytes()).hexdigest()
            except FileNotFoundError:pass
        return result
    return app,shutdown

run(factory,'telegram.forensics',str(root/'modules/telegram-forensics/ui'))
