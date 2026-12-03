"""Synthetic identities and evidence only. Never uses real Telegram sessions."""
import asyncio
import copy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import test_account_isolation as isolation_tests
import test_tg_workspace as workspace_tests
from apkfx import telegram_mgr as tm, account_isolation as iso, tg_quality, storage_manager as sm, storage_policy as sp


class CaseLinkTests(unittest.TestCase):
    setUp=isolation_tests.IsolationTests.setUp
    tearDown=isolation_tests.IsolationTests.tearDown
    archive=isolation_tests.IsolationTests.archive

    def authorized(self):
        tm.import_authkey(self.aid,2,b'A'*256)
        iso.bind_identity(iso.lookup(self.aid),SimpleNamespace(id=100))
        return iso.lookup(self.aid)

    def linked(self):
        self.authorized()
        return iso.associate(self.aid,'case-B')

    def test_one_vault_distinct_archives_and_idempotent_link(self):
        a=self.authorized(); root=self.archive(self.aid,'原案件')
        original=(root/'result.json').read_bytes()
        b=iso.associate(self.aid,'case-B'); second=iso.associate(self.aid,'case-B')
        self.assertEqual(b['account_id'],second['account_id'])
        self.assertNotEqual(b['account_id'],self.aid)
        entry=iso.lookup(b['account_id'])
        self.assertEqual(iso.vault_path(entry),iso.vault_path(a))
        self.assertNotEqual(iso.root_for(entry),iso.root_for(a))
        self.assertEqual(b['acquisitions'],[])
        self.assertEqual(original,(root/'result.json').read_bytes())
        self.assertEqual(iso.authorization(entry)['auth_key'],iso.authorization(a)['auth_key'])
        iso.bind_identity(entry,SimpleNamespace(id=100))
        with self.assertRaises(ValueError): iso.bind_identity(iso.lookup(self.bid),SimpleNamespace(id=100))

    def test_unlink_owner_keeps_other_case_authorized_and_originals(self):
        b=self.linked(); self.archive(self.aid,'A')
        r=self.client.patch('/api/tg/accounts/'+self.aid+'/association',json={'linked':False})
        self.assertEqual(r.status_code,200,r.text)
        with self.assertRaises(ValueError): tm.start_acquisition(self.aid,{})
        self.assertTrue(iso.authorization(iso.lookup(b['account_id'])))
        self.assertEqual(self.client.get('/api/tg/data/'+self.aid).status_code,200)
        tm.create_case('case-C')
        self.assertEqual(iso.associate(b['account_id'],'case-C')['case_id'],'case-C')
        iso.set_association(self.aid,True)
        self.assertTrue(iso.authorization(iso.lookup(self.aid)))

    def test_link_cannot_replace_auth_or_access_other_case_media(self):
        b=self.linked(); root=self.archive(self.aid,'only A'); aid=b['account_id']
        with self.assertRaises(ValueError):tm.import_authkey(aid,2,b'Z'*256)
        path=tm._archive_relative(str(root/'media/same.png'))
        self.assertEqual(self.client.get('/api/tg/media',params={'name':aid,'p':path}).status_code,403)
        r=self.client.get('/api/tg/sync/'+aid,headers={'X-TG-Account-ID':self.aid})
        self.assertEqual(r.status_code,403)

    def test_global_credentials_removal_guards_every_case_and_preserves_data(self):
        b=self.linked(); aid=b['account_id']; root=self.archive(aid,'B')
        self.sync.rows[aid]={'state':'waiting'}
        self.assertEqual(self.client.delete('/api/tg/accounts/'+self.aid).status_code,409)
        self.sync.rows[aid]={'state':'paused'}
        self.assertEqual(self.client.delete('/api/tg/accounts/'+aid).status_code,200)
        self.assertFalse(iso.authorization(iso.lookup(self.aid)))
        self.assertFalse(iso.authorization(iso.lookup(aid)))
        self.assertTrue((root/'result.json').exists())

    def test_identity_connection_lease_is_cross_process(self):
        b=self.linked(); a=iso.lookup(self.aid); gate=iso.lock_for(a)
        self.assertIs(gate,iso.lock_for(iso.lookup(b['account_id'])))
        code="from apkfx import telegram_mgr as tm,account_isolation as i; import sys; tm.WORK=sys.argv[1]; tm._REGISTRY_PATH=sys.argv[2]; g=i.lock_for(i.lookup(sys.argv[3])); ok=g.acquire(False); print(ok); g.release() if ok else None"
        args=[sys.executable,'-c',code,str(self.root),tm._REGISTRY_PATH,b['account_id']]
        self.assertTrue(gate.acquire(False))
        try:self.assertEqual(subprocess.check_output(args,text=True).strip(),'False')
        finally:gate.release()
        self.assertEqual(subprocess.check_output(args,text=True).strip(),'True')

    def test_late_metadata_cannot_restore_unlinked_association(self):
        b=self.linked(); stale=iso.lookup(b['account_id'])
        iso.set_association(b['account_id'],False)
        tm._update_account(stale['name'],stale)
        self.assertEqual(iso.lookup(b['account_id'])['association_status'],'unlinked')


class StorageTests(unittest.TestCase):
    setUp=workspace_tests.WorkspaceTests.setUp
    tearDown=workspace_tests.WorkspaceTests.tearDown
    wait=workspace_tests.WorkspaceTests.wait
    start=workspace_tests.WorkspaceTests.start

    def seed(self):
        self.fake.add(2,media=True);self.start(media=True);self.wait()
        row=tm.list_acquisitions('fixture')[0]
        return row,tg_quality.verify('fixture',row['acquisition_id'])

    def test_migrate_old_references_seals_media_and_checkpoints_then_cleanup(self):
        row,before=self.seed();self.assertTrue(before['valid'],before)
        old=Path(tm._case_registry()['test-case']['root']).resolve()
        old_ref=tm.acquisition_data('fixture')['dialogs'][0]['messages'][0]['media_file']
        point=(iso.root_for(self.entry)/'state'/'checkpoint-fixture.json');point.write_text('{"22":2}')
        with tempfile.TemporaryDirectory(prefix='tg-migration-') as dest:
            target=Path(dest).resolve()/'moved-case'
            receipt=sm.migrate('test-case',str(target))
            self.assertTrue(old.exists()); self.assertTrue(target.exists())
            self.assertEqual(Path(tm._resolve_archive_reference(old_ref)).read_bytes(),b'SYNTHETIC MEDIA 1')
            self.assertTrue(tm.resolve_archive_media_path(old_ref))
            self.assertEqual(tm.acquisition_data('fixture')['stats']['messages'],2)
            self.assertEqual((iso.root_for(iso.lookup(self.entry['account_id']))/'state/checkpoint-fixture.json').read_text(),'{"22":2}')
            self.assertTrue(tg_quality.verify('fixture',row['acquisition_id'])['valid'])
            sm.clean_previous(receipt['id']);self.assertFalse(old.exists())
            with self.assertRaises(ValueError): tm.create_case('reuse-old-path',save_path=str(old))
            self.assertTrue(tg_quality.verify('fixture',row['acquisition_id'])['valid'])
            self.assertTrue(Path(tm._resolve_archive_reference(old_ref)).exists())

    def test_failed_copy_never_switches_root(self):
        self.seed();old=tm._case_registry()['test-case']['root']
        with tempfile.TemporaryDirectory(prefix='tg-migration-fail-') as dest:
            target=Path(dest).resolve()/'new'
            with patch.object(sm.shutil,'copy2',side_effect=OSError('synthetic disk full')):
                with self.assertRaises(OSError):sm.migrate('test-case',str(target))
            self.assertEqual(tm._case_registry()['test-case']['root'],old)
            self.assertEqual(tm.acquisition_data('fixture')['stats']['messages'],2)

    def test_cleanup_refuses_changed_source_and_damaged_target(self):
        row,_=self.seed()
        with tempfile.TemporaryDirectory(prefix='tg-migration-verify-') as dest:
            receipt=sm.migrate('test-case',str(Path(dest).resolve()/'new'))
            extra=Path(receipt['source'])/'extra-evidence';extra.write_bytes(b'added')
            with self.assertRaises(ValueError):sm.clean_previous(receipt['id'])
            extra.unlink()
            media=Path(tm._resolve_archive_reference(tm.acquisition_data('fixture')['dialogs'][0]['messages'][0]['media_file']))
            media.write_bytes(b'changed')
            with self.assertRaises(ValueError):sm.clean_previous(receipt['id'])
            self.assertTrue(Path(receipt['source']).exists())

    def test_destination_rejects_existing_overlap_and_relative(self):
        case=tm._case_registry()['test-case']
        for target in ('relative',case['root'],str(Path(case['root'])/'nested'),str(self.root/'nested')):
            with self.assertRaises(ValueError): sm.preview('test-case',target)

    def test_policy_enforces_actual_stream_size_and_cleans_partial(self):
        sp.save(self.entry,{'file_mb':1,'batch_mb':0,'reserve_mb':0,'media_types':['photo']})
        class Large:
            async def download_media(self,message,file):
                file.write(b'A'*700000);file.write(b'B'*700000)
        self.fake.add(1,media=True)
        budget=sp.Budget(self.entry);target=iso.root_for(self.entry)/'stream-test'
        with self.assertRaises(sp.StoragePolicyLimit): asyncio.run(budget.download(Large(),self.fake.messages[0],str(target)))
        self.assertEqual(list(target.parent.glob('stream-test*')),[])
        self.assertEqual(budget.used,700000)

    def test_batch_budget_is_shared_and_type_limit_keeps_evidence(self):
        sp.save(self.entry,{'file_mb':0,'batch_mb':1,'reserve_mb':0,'media_types':['photo']})
        budget=sp.Budget(self.entry)
        class Medium:
            async def download_media(self,message,file):file.write(b'A'*600000)
        self.fake.add(2,media=True);root=iso.root_for(self.entry)
        asyncio.run(budget.download(Medium(),self.fake.messages[0],str(root/'one')))
        with self.assertRaises(sp.StoragePolicyLimit):asyncio.run(budget.download(Medium(),self.fake.messages[1],str(root/'two')))
        with self.assertRaises(sp.StoragePolicyLimit):budget.check('video',1)
        sp.save(self.entry,{'file_mb':0,'batch_mb':0,'reserve_mb':0,'media_types':[]})
        self.start(media=True);state=self.wait()
        self.assertEqual(state['state'],'done');self.assertEqual(state['checkpoints'].get('22',0),2)
        data=tm.acquisition_data('fixture')
        self.assertEqual(data['stats']['messages'],2)
        self.assertEqual(data['dialogs'][0]['messages'][0]['media_skipped'],'excluded_by_storage_policy')
        self.assertEqual(self.fake.downloads,[])

    def test_space_reserve_and_policy_validation(self):
        budget=sp.Budget(self.entry)
        with patch.object(sp.shutil,'disk_usage',return_value=SimpleNamespace(free=1)):
            with self.assertRaises(sp.StoragePolicyLimit): budget.check('photo',1,1)
        for data in ({'file_mb':-1},{'file_mb':True},{'batch_mb':1.5},{'media_types':['exe']}):
            with self.assertRaises(ValueError):sp.validate(data)

    def test_stream_budget_failure_seals_reason_and_does_not_advance(self):
        sp.save(self.entry,{'file_mb':1,'batch_mb':0,'reserve_mb':0,'media_types':['photo']})
        async def large(message,file): file.write(b'X'*(1024**2+1))
        self.fake.download_media=large;self.fake.add(1,media=True)
        self.start(media=True);state=self.wait()
        self.assertEqual(state['state'],'error')
        self.assertEqual(state['checkpoints'].get('22',0),0)
        data=tm.acquisition_data('fixture');row=data['dialogs'][0]['messages'][0]
        self.assertEqual(row['media_error_type'],'StoragePolicyLimit')
        self.assertNotIn('media_file',row)
        self.assertTrue(tg_quality.verify('fixture',tm.list_acquisitions('fixture')[0]['acquisition_id'])['valid'])

    def test_maintenance_blocks_new_requests_and_resets_on_error(self):
        app=SimpleNamespace(state=SimpleNamespace(tg_sync=self.manager))
        svc=sm.StorageService(app)
        def work():
            self.assertTrue(svc.busy)
            raise RuntimeError('synthetic interruption')
        with self.assertRaises(RuntimeError):svc.run(work)
        self.assertFalse(svc.busy)

    def test_storage_operation_refuses_active_jobs(self):
        app=SimpleNamespace(state=SimpleNamespace(account_pool=SimpleNamespace(busy=lambda:True),tg_sync=self.manager))
        svc=sm.StorageService(app)
        with self.assertRaises(ValueError):svc.run(lambda: self.fail('must not run'))
        self.assertFalse(svc.busy)
