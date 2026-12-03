"""No Telegram network access: exercise real seals and cursors with synthetic TL objects."""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from telethon.tl import types
from apkfx import telegram_mgr as tm
from apkfx import tg_workspace as ws
from apkfx import evidence_signing


class FakeTelegram:
    def __init__(self):
        self.messages = []; self.downloads=[]; self.fail_media=False; self.calls=[]; self.connected=0
        self.entity=types.User(id=22, first_name='合成客服')
        self.dialog=SimpleNamespace(id=22,name='合成聊天',unread_count=0,is_group=False,is_channel=False,
                                    entity=self.entity,input_entity=22,date=datetime.now(timezone.utc))
    def add(self,count,media=False):
        start=len(self.messages)
        for n in range(start+1,start+count+1):
            self.messages.append(types.Message(id=n,peer_id=types.PeerUser(22),from_id=types.PeerUser(22),
                date=datetime(2026,10,3,tzinfo=timezone.utc),message=f'合成消息 {n}',
                media=types.MessageMediaPhoto(photo=types.PhotoEmpty(id=n)) if media else None))
    async def connect(self): self.connected+=1
    async def disconnect(self): self.connected-=1
    async def is_user_authorized(self): return True
    async def iter_dialogs(self,limit=None): yield self.dialog
    async def iter_messages(self,peer,limit=None,min_id=0,offset_id=0,reverse=False,max_id=0,ids=None):
        self.calls.append({'min_id':min_id,'reverse':reverse,'limit':limit})
        rows=[m for m in self.messages if m.id>min_id and (not offset_id or m.id<offset_id) and (not max_id or m.id<max_id) and (ids is None or m.id in ids)]
        rows.sort(key=lambda m:m.id,reverse=not reverse)
        for m in rows[:limit] if limit else rows: yield m
    async def get_messages(self,peer,limit=1): return self.messages[-limit:][::-1]
    async def download_media(self,message,file):
        self.downloads.append(message.id)
        if self.fail_media: raise OSError('synthetic media failure')
        if hasattr(file,'write'):
            file.write(b'SYNTHETIC MEDIA '+str(message.id).encode()); return file
        target=Path(str(file)+'.jpg');target.write_bytes(b'SYNTHETIC MEDIA '+str(message.id).encode());return str(target)


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='packagetrace-tg-workspace-'); self.root=Path(self.temp.name)
        values={'WORK':str(self.root),'ACCOUNTS_DIR':str(self.root/'tg_accounts'),
                '_REGISTRY_PATH':str(self.root/'tg_accounts/registry.json'),'_CASES_PATH':str(self.root/'tg_accounts/cases.json'),
                '_JOB_DIR':str(self.root/'tg_accounts/state/jobs'),'_JOBS':{}}
        self.patches=[patch.object(tm,k,v) for k,v in values.items()]
        self.patches+=[patch.object(evidence_signing,'DEFAULT_KEY_DIR',self.root/'keys')]
        for p in self.patches:p.start()
        self.entry=tm._account_entry_or_create('fixture',case_id='test-case')
        session=Path(tm._account_paths(self.entry)['session'])
        with sqlite3.connect(session) as db:
            db.execute('CREATE TABLE sessions (dc_id INTEGER,server_address TEXT,port INTEGER,auth_key BLOB)')
            db.execute('INSERT INTO sessions VALUES (2,?,?,?)',('127.0.0.1',443,b'A'*256))
        db.close()
        self.fake=FakeTelegram()
        self.client_patch=patch.object(tm,'_telethon_client',side_effect=lambda entry,**kw:self.fake);self.client_mock=self.client_patch.start()
        self.manager=ws.SyncManager(self.root)
    def tearDown(self):
        self.manager.shutdown()
        for run in self.manager.runs.values():run['thread'].join(10)
        self.client_patch.stop()
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def files(self):return {str(p.relative_to(self.root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob('*') if p.is_file()}
    def wait(self):
        self.manager.runs[self.entry['account_id']]['thread'].join(15)
        self.assertFalse(self.manager.runs[self.entry['account_id']]['thread'].is_alive())
        return self.manager.status('fixture')
    def start(self,**kw):return self.manager.start('fixture',{'dialog_ids':[22],'continuous':False,'retry_limit':0,**kw})

    def test_live_readonly_memory_credentials_pagination_no_download_or_disk_changes(self):
        self.fake.add(205,media=True);before=self.files()
        dialogs=asyncio.run(ws.online_dialogs('fixture'))
        self.assertEqual(dialogs['items'][0]['id'],22)
        latest=asyncio.run(ws.online_messages('fixture',22))
        older=asyncio.run(ws.online_messages('fixture',22,latest['before']))
        self.assertEqual([m['id'] for m in latest['items']],list(range(106,206)))
        self.assertEqual([m['id'] for m in older['items']],list(range(6,106)))
        self.assertEqual(before,self.files());self.assertEqual(self.fake.downloads,[]);self.assertEqual(self.fake.connected,0)
        session=self.client_mock.call_args.kwargs['session']
        self.assertEqual(type(session).__name__,'MemorySession')
        self.assertEqual(session.auth_key.key,b'A'*256)
        self.assertTrue(all('media_file' not in m for m in latest['items']))

    def test_incremental_drains_backlog_then_only_new_messages_and_no_empty_batches(self):
        self.fake.add(605)
        self.start();state=self.wait();self.assertEqual(state['state'],'done',state)
        self.assertEqual(state['checkpoints']['22'],605);self.assertEqual(state['batches'],2)
        original_files={k:v for k,v in self.files().items() if '/acquisitions/' in k}
        data=tm.acquisition_data('fixture');self.assertEqual(data['stats']['messages'],605)
        self.assertTrue(all(c['reverse'] for c in self.fake.calls))
        self.fake.add(3);self.start();state=self.wait();self.assertEqual(state['checkpoints']['22'],608)
        self.assertEqual(tm.acquisition_data('fixture')['stats']['messages'],608)
        self.assertTrue(all(self.files()[k]==v for k,v in original_files.items()))
        batches=state['batches'];self.start();state=self.wait();self.assertEqual(state['batches'],batches)
        self.assertEqual(self.fake.downloads,[])

    def test_media_failure_pauses_without_cursor_and_retry_preserves_old_batch(self):
        self.fake.add(2,media=True);self.fake.fail_media=True
        self.start(media=True);state=self.wait();self.assertEqual(state['state'],'error',state)
        self.assertEqual(state['checkpoints'].get('22',0),0)
        failed={k:v for k,v in self.files().items() if '/acquisitions/' in k}
        self.fake.fail_media=False;self.start(media=True);state=self.wait()
        self.assertEqual(state['state'],'done',state);self.assertEqual(state['checkpoints']['22'],2)
        self.assertEqual(self.fake.downloads,[1,2,1,2])
        self.assertEqual(state['batches'],1)
        self.assertTrue(all(self.files()[k]==v for k,v in failed.items()))
        self.assertEqual(tm.acquisition_data('fixture')['stats']['messages'],2)

    def test_continuous_stop_restart_paused_and_duplicate_start_rejected(self):
        self.start(continuous=True,interval=10)
        deadline=time.monotonic()+5
        while self.manager.status('fixture')['state']!='waiting' and time.monotonic()<deadline:time.sleep(.02)
        with self.assertRaises(ValueError):self.start()
        self.manager.stop('fixture');self.assertEqual(self.wait()['state'],'paused')
        self.manager.update('fixture',state='waiting',checkpoints={'22':9})
        resumed=ws.SyncManager(self.root)
        self.assertEqual(resumed.status('fixture')['state'],'paused');self.assertEqual(resumed.runs,{})
        self.assertEqual(resumed.status('fixture')['checkpoints']['22'],9)

    def test_selection_and_scope_validation(self):
        for value in ([],list(range(1,22)),['bad']):
            with self.assertRaises(ValueError):self.manager.start('fixture',{'dialog_ids':value})
        with self.assertRaises(ValueError):self.manager.start('missing',{'dialog_ids':[22]})
        tm._JOBS['foreign']={'job_id':'foreign','account_id':self.entry['account_id'],'status':'running'}
        with self.assertRaises(ValueError):self.start()
        with self.assertRaises(ValueError):tm._selection_defaults({'sync_min_ids':[]})

    def test_legacy_incremental_cursor_written_only_after_seal_success(self):
        self.fake.add(3)
        opts=ws.selection([22],{},False);opts['update_cursors']=True
        paths=tm._account_paths(self.entry)
        seal=tm._seal_acquisition
        def checked(*args,**kwargs):
            self.assertFalse(Path(paths['cursors']).exists())
            return seal(*args,**kwargs)
        with patch.object(tm,'_seal_acquisition',side_effect=checked):
            result=asyncio.run(tm._acquire('fixture',opts,'synthetic',threading.Event()))
        self.assertEqual(result['status'],'done')
        self.assertEqual(tm._read_account_cursors(self.entry)['dialogs']['22']['last_message_id'],3)

    def test_failed_seal_does_not_commit_cursor(self):
        self.fake.add(2)
        opts=ws.selection([22],{},False);opts['update_cursors']=True
        with patch.object(tm,'_seal_acquisition',side_effect=OSError('synthetic disk full')):
            with self.assertRaises(OSError):asyncio.run(tm._acquire('fixture',opts,'synthetic',threading.Event()))
        self.assertFalse(Path(tm._account_paths(self.entry)['cursors']).exists())

    def test_existing_archive_sets_new_only_baseline(self):
        self.fake.add(5)
        opts=ws.selection([22],{},False);opts.update(resume_from_cursor=False,msg_limit=2)
        result=asyncio.run(tm._acquire('fixture',opts,'synthetic',threading.Event()))
        self.assertEqual(result['status'],'done')
        self.fake.add(1);self.start();state=self.wait()
        self.assertEqual(state['checkpoints']['22'],6)
        ids=[m['id'] for m in tm.acquisition_data('fixture')['dialogs'][0]['messages']]
        self.assertEqual(sorted(ids),[4,5,6])


if __name__=='__main__':unittest.main()
