"""Synthetic multi-account fixtures only; no Telegram network or real credentials."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import importlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from apkfx import telegram_mgr as tm
from apkfx import account_isolation as iso
from apkfx.tg_workspace import SyncManager, install as install_workspace
from apkfx.account_routes import install as install_accounts


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='tg-account-isolation-')
        self.root = Path(self.temp.name).resolve()
        values = {'WORK': str(self.root), 'ACCOUNTS_DIR': str(self.root/'tg_accounts'),
                  '_REGISTRY_PATH': str(self.root/'tg_accounts/registry.json'),
                  '_CASES_PATH': str(self.root/'tg_accounts/cases.json'),
                  '_JOB_DIR': str(self.root/'tg_accounts/state/jobs'), '_JOBS': {}}
        self.patches = [patch.object(tm, k, v) for k, v in values.items()]
        self.patches.append(patch.dict(os.environ, {'PACKAGETRACE_TG_DATA': str(self.root)}))
        for p in self.patches: p.start()
        tm.create_case('case-A', '案件 A'); tm.create_case('case-B', '案件 B')
        self.a = iso.create_account('case-A', '同名账号')
        self.b = iso.create_account('case-B', '同名账号')
        self.aid = self.a['account_id']; self.bid = self.b['account_id']
        from apkfx import tg_service
        self.app = importlib.reload(tg_service).app
        self.sync = install_workspace(self.app, self.root)
        install_accounts(self.app)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.sync.shutdown(); self.client.close()
        for p in reversed(self.patches): p.stop()
        self.temp.cleanup()

    def archive(self, aid, text):
        entry = iso.lookup(aid)
        root = iso.root_for(entry)/'acquisitions'/'same-batch'
        root.mkdir(parents=True, exist_ok=True)
        tm._write_json_atomic(str(root/'result.json'), {'acquisition_id':'same-batch','status':'done',
            'account':{'account_id':aid,'case_id':entry['case_id']},'stats':{'messages':1,'dialogs':1},
            'dialogs':[{'id':22,'name':'同名聊天','messages':[{'id':1,'text':text,'date':'2026-10-03T00:00:00+00:00'}]}]})
        (root/'media').mkdir(exist_ok=True); (root/'media'/'same.png').write_bytes(text.encode())
        return root

    def test_same_labels_distinct_ids_and_rename_preserves_archive(self):
        self.assertNotEqual(self.aid, self.bid)
        root = self.archive(self.aid, 'A 的记录'); before=(root/'result.json').read_bytes()
        oldroot=iso.root_for(iso.lookup(self.aid))
        r=self.client.patch('/api/tg/accounts/'+self.aid,json={'display_name':'新的备注'})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['account_id'], self.aid)
        self.assertEqual(r.json()['display_name'],'新的备注')
        self.assertEqual(iso.root_for(iso.lookup(self.aid)),oldroot)
        self.assertEqual(before,(root/'result.json').read_bytes())
        with self.assertRaises(ValueError): iso.lookup('新的备注')

    def test_account_query_message_ids_and_search_are_separate(self):
        self.archive(self.aid,'A 的消息'); self.archive(self.bid,'B 的消息')
        a=self.client.get('/api/tg/data/'+self.aid)
        b=self.client.get('/api/tg/data/'+self.bid)
        self.assertEqual(a.status_code,200,a.text); self.assertEqual(b.status_code,200,b.text)
        self.assertEqual(a.json()['dialogs'][0]['messages'][0]['text'],'A 的消息')
        self.assertEqual(b.json()['dialogs'][0]['messages'][0]['text'],'B 的消息')
        self.assertEqual(self.client.get('/api/tg/data/'+self.aid,params={'case_id':'case-B'}).status_code,403)
        self.assertEqual(self.client.get('/api/tg/data/'+self.aid,headers={'X-TG-Account-ID':self.bid}).status_code,403)

    def test_foreign_media_and_credentials_denied(self):
        ar=self.archive(self.aid,'A'); br=self.archive(self.bid,'B')
        good=tm._archive_relative(str(ar/'media/same.png'))
        foreign=tm._archive_relative(str(br/'media/same.png'))
        self.assertEqual(self.client.get('/api/tg/media',params={'name':self.aid,'p':good}).content,b'A')
        self.assertEqual(self.client.get('/api/tg/media',params={'name':self.aid,'p':foreign}).status_code,403)
        self.assertEqual(self.client.get('/api/tg/media',params={'p':foreign}).status_code,422)
        self.assertEqual(self.client.get('/api/tg/media',params={'name':self.aid,'p':'../credentials/'+self.bid+'.dpapi'}).status_code,404)

    def test_foreign_job_cannot_read_or_cancel(self):
        job=tm._new_job(self.bid,{})
        url='/api/tg/jobs/'+job['job_id']
        self.assertEqual(self.client.get(url,params={'name':self.aid}).status_code,403)
        self.assertEqual(self.client.post(url+'/cancel',params={'name':self.aid}).status_code,403)
        self.assertFalse(tm.get_job(job['job_id'])['cancel_requested'])
        self.assertEqual(self.client.get(url,params={'name':self.bid}).status_code,200)
        self.assertEqual(self.client.get(url).status_code,422)

    def test_swapped_archive_pointer_blocked_before_export(self):
        br=self.archive(self.bid,'B'); entry=iso.lookup(self.aid)
        entry['acquisitions']=[{'acquisition_id':'foreign','root':tm._archive_relative(str(br)),
                               'result':tm._archive_relative(str(br/'result.json'))}]
        tm._update_account(entry['name'],entry)
        for url in ('/api/tg/data/','/api/tg/export/'):
            r=self.client.get(url+self.aid)
            self.assertEqual(r.status_code,422,r.text)

    def test_dpapi_migration_roundtrip_and_no_plaintext_fallback(self):
        entry=iso.lookup(self.aid);path=iso.root_for(entry)/'private/account.session'
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE sessions(dc_id INTEGER,server_address TEXT,port INTEGER,auth_key BLOB)')
            db.execute('INSERT INTO sessions VALUES(2,?,?,?)',('127.0.0.1',443,b'A'*256))
        db.close()
        evidence=self.archive(self.aid,'原始资料');before=(evidence/'result.json').read_bytes()
        iso.migrate_credentials(entry)
        self.assertFalse(path.exists());self.assertNotIn(b'A'*32,iso.vault_path(entry).read_bytes())
        self.assertEqual(iso.make_session(entry,readonly=True).auth_key.key,b'A'*256)
        self.assertEqual(before,(evidence/'result.json').read_bytes())
        iso.vault_path(entry).write_bytes(b'corrupted')
        with self.assertRaises(ValueError):iso.make_session(entry)

    def test_copied_credential_blob_rejected_for_other_account(self):
        entry=iso.lookup(self.aid);other=iso.lookup(self.bid)
        iso.vault_path(other).write_bytes(iso.vault_path(entry).read_bytes())
        with self.assertRaisesRegex(ValueError,'不匹配'):iso.read_vault(other)

    def test_session_save_is_encrypted_and_roundtrips(self):
        from telethon.crypto import AuthKey
        entry=iso.lookup(self.aid);session=iso.make_session(entry)
        session.set_dc(2,'127.0.0.1',443);session.auth_key=AuthKey(b'B'*256);session.save();session.close()
        self.assertEqual(iso.make_session(entry).auth_key.key,b'B'*256)
        self.assertFalse((iso.root_for(entry)/'private/account.session').exists())

    def test_phone_verification_failure_disconnects_and_login_hash_is_protected(self):
        entry=iso.lookup(self.aid);entry['phone_code_hash']='synthetic-sensitive-code-hash'
        tm._update_account(entry['name'],entry)
        self.assertNotIn('synthetic-sensitive-code-hash',Path(tm._REGISTRY_PATH).read_text(encoding='utf-8'))
        self.assertNotIn('synthetic-sensitive-code-hash',(iso.root_for(entry)/'account.json').read_text(encoding='utf-8'))
        self.assertEqual(tm._account_entry_or_create(self.aid)['phone_code_hash'],'synthetic-sensitive-code-hash')
        fake=SimpleNamespace(connect=AsyncMock(),is_user_authorized=AsyncMock(return_value=False),
                             sign_in=AsyncMock(side_effect=ValueError('wrong code')),disconnect=AsyncMock())
        with patch.object(tm,'_telethon_client',return_value=fake):
            with self.assertRaises(ValueError):asyncio.run(tm._live_sign_in(self.aid,'123'))
        fake.disconnect.assert_awaited_once()

    def test_import_key_uses_protected_session_and_does_not_return_secrets(self):
        r=self.client.post('/api/tg/import-key',data={'name':self.aid,'dc_id':'2','auth_key':(b'Z'*256).hex(),'case_id':'case-A'})
        self.assertEqual(r.status_code,200,r.text)
        self.assertNotIn((b'Z'*32).hex(),r.text)
        self.assertEqual(r.json()['name'],self.aid)
        self.assertEqual(iso.make_session(iso.lookup(self.aid)).auth_key.key,b'Z'*256)

    def test_foreign_identity_inside_copied_result_is_not_merged(self):
        root=self.archive(self.aid,'foreign')
        row=json.loads((root/'result.json').read_text(encoding='utf-8'));row['account']['account_id']=self.bid
        tm._write_json_atomic(str(root/'result.json'),row)
        self.assertEqual(self.client.get('/api/tg/data/'+self.aid).status_code,422)
        bad=self.client.get('/api/tg/jobs/..%5Cregistry',params={'name':self.aid})
        self.assertEqual(bad.status_code,422)

    def test_remove_credentials_keeps_evidence_and_other_account(self):
        root=self.archive(self.aid,'A');before=(root/'result.json').read_bytes()
        bfile=iso.vault_path(iso.lookup(self.bid));bhash=hashlib.sha256(bfile.read_bytes()).hexdigest()
        r=self.client.delete('/api/tg/accounts/'+self.aid)
        self.assertEqual(r.status_code,200,r.text);self.assertTrue(r.json()['archives_preserved'])
        self.assertFalse(iso.vault_path(iso.lookup(self.aid)).exists())
        self.assertEqual(iso.lookup(self.aid)['status'],'revoked')
        self.assertEqual(before,(root/'result.json').read_bytes())
        self.assertEqual(hashlib.sha256(bfile.read_bytes()).hexdigest(),bhash)
        self.assertEqual(self.client.get('/api/tg/data/'+self.aid).status_code,200)

    def test_identity_mismatch_and_duplicate_identity_blocked(self):
        a=iso.lookup(self.aid);b=iso.lookup(self.bid)
        iso.bind_identity(a,SimpleNamespace(id=100))
        with self.assertRaisesRegex(ValueError,'不一致'):iso.bind_identity(a,SimpleNamespace(id=200))
        with self.assertRaisesRegex(ValueError,'已登记'):iso.bind_identity(b,SimpleNamespace(id=100))
        iso.bind_identity(b,SimpleNamespace(id=200))
        self.assertEqual(iso.lookup(self.aid)['telegram_user_id'],'100')

    def test_connection_defaults_frozen_and_changes_account_only(self):
        a=iso.lookup(self.aid);b=iso.lookup(self.bid);before=copy.deepcopy(iso.credential_config(b))
        with patch.dict(os.environ,{'TG_PROXY':'socks5://127.0.0.1:19999','TG_API_ID':'999'}):
            self.assertEqual(iso.credential_config(b),before)
        r=self.client.patch('/api/tg/accounts/'+self.aid+'/connection',json={'proxy_url':'socks5://user:secret@127.0.0.1:1080'})
        self.assertEqual(r.status_code,200,r.text);self.assertNotIn('secret',r.text)
        self.assertEqual(iso.credential_config(b),before)
        self.assertNotIn('secret',self.client.get('/api/tg/account-center').text)

    def test_parallel_registry_updates_do_not_lose_accounts_or_rename(self):
        def make(n):return iso.create_account('case-A','同名账号')
        with ThreadPoolExecutor(max_workers=6) as pool:created=list(pool.map(make,range(12)))
        self.assertEqual(len(tm._registry()),14)
        old=iso.lookup(self.aid);iso.rename(self.aid,'新备注')
        old['verified']=True;tm._update_account(old['name'],old)
        self.assertEqual(iso.lookup(self.aid)['display_name'],'新备注')

    def test_cross_case_reassignment_and_overlapping_roots_blocked(self):
        with self.assertRaises(ValueError):tm._account_entry_or_create(self.aid,case_id='case-B')
        root=tm._case_registry()['case-A']['root']
        with self.assertRaises(ValueError):tm.create_case('nested',save_path=str(Path(root)/'nested'))
        with self.assertRaises(ValueError):tm.create_case('case-A',save_path=str(self.root/'moved'))
        a=iso.lookup(self.aid);a['account_root']=str(iso.root_for(iso.lookup(self.bid)))
        with self.assertRaises(ValueError):iso.root_for(a)

    def test_sync_migrates_legacy_keys_and_keeps_independent_checkpoints(self):
        tm._write_json_atomic(str(self.root/'legacy-sync.json'),{})
        self.sync.rows={self.aid:{'state':'waiting','dialog_ids':[22],'checkpoints':{'22':10}},
                        self.bid:{'state':'paused','dialog_ids':[22],'checkpoints':{'22':20}}}
        self.sync.save();new=SyncManager(self.root)
        self.assertEqual(new.status(self.aid)['state'],'paused')
        self.assertEqual(new.status(self.aid)['checkpoints']['22'],10)
        self.assertEqual(new.status(self.bid)['checkpoints']['22'],20)
        new.stop(self.aid);self.assertEqual(new.status(self.bid)['checkpoints']['22'],20)

    def test_connections_serialize_per_account_and_release_after_cancel(self):
        from telethon import TelegramClient
        from telethon.sessions import MemorySession
        cls=iso.client_class()
        async def scenario():
            a=cls(MemorySession(),123,'0'*32);a._account_entry=iso.lookup(self.aid)
            b=cls(MemorySession(),123,'0'*32);b._account_entry=iso.lookup(self.bid)
            waiting=cls(MemorySession(),123,'0'*32);waiting._account_entry=iso.lookup(self.aid)
            await a.connect();await b.connect()
            task=asyncio.create_task(waiting.connect());await asyncio.sleep(.12)
            self.assertFalse(task.done());self.assertTrue(iso.lock_for(iso.lookup(self.bid)).locked())
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task
            await a.disconnect();await b.disconnect()
            await waiting.connect();await waiting.disconnect()
            self.assertFalse(iso.lock_for(iso.lookup(self.aid)).locked())
        with patch.object(TelegramClient,'connect',new=AsyncMock()),patch.object(TelegramClient,'is_user_authorized',new=AsyncMock(return_value=False)),patch.object(TelegramClient,'_disconnect_coro',new=AsyncMock()):
            asyncio.run(scenario())


if __name__=='__main__':unittest.main()
