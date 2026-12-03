"""Synthetic interrupted transfer and scoped delivery tests. No Telegram account."""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from telethon.tl import types
from telethon import errors
import test_tg_workspace as fixture
from apkfx import telegram_mgr as tm, account_isolation as iso, tg_workspace as ws
from apkfx import media_resume as mr, storage_policy as policy, folder_delivery as delivery, task_health


def document(identity=99, reference=b'first'):
    return types.Message(id=7,peer_id=types.PeerUser(22),date=datetime.now(timezone.utc),message='附件',
        media=types.MessageMediaDocument(document=types.Document(id=identity,access_hash=123,file_reference=reference,
            date=datetime.now(timezone.utc),mime_type='application/pdf',size=mr.CHUNK*3+123,dc_id=2,attributes=[])))


class DownloadClient:
    def __init__(self):self.content=b'A'*mr.CHUNK+b'B'*mr.CHUNK+b'C'*mr.CHUNK+b'last'+b'Z'*119;self.offsets=[];self.fail_at=None;self.expired=False;self.replacement=document(reference=b'fresh');self.refreshes=0;self.closed=0
    def iter_download(self,location,*,offset,**kw):
        self.offsets.append(offset)
        async def stream():
            try:
                if self.expired and location.file_reference==b'first':raise errors.FileReferenceExpiredError(None)
                for pos in range(offset,len(self.content),mr.CHUNK):
                    if self.fail_at is not None and pos>=self.fail_at:raise ConnectionError('synthetic disconnect')
                    yield self.content[pos:pos+mr.CHUNK]
            finally:self.closed+=1
        return stream()
    async def get_messages(self,peer,ids):self.refreshes+=1;return self.replacement


class DeliveryResumeTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.output=tempfile.TemporaryDirectory(prefix='tg-delivery-output-')
        self.deliver=delivery.DeliveryManager()
    def tearDown(self):
        self.deliver.shutdown();self.output.cleanup();fixture.WorkspaceTests.tearDown(self)
    def path(self,name='file'):return iso.root_for(self.entry)/(name)
    def acquire(self):
        self.fake.add(3,media=True)
        self.fake.messages[0].message='<script>alert(1)</script>范围内'
        self.fake.messages[1].message='OUTSIDE-SELECTED-SCOPE'
        return asyncio.run(tm._acquire('fixture',ws.selection([22],{},True),'synthetic',threading.Event()))
    def run_download(self,client,target='media'):
        budget=policy.Budget(self.entry)
        return asyncio.run(budget.download(client,document(),self.path(target)))
    def preview(self,**kw):return self.deliver.preview('fixture',{'target':str(Path(self.output.name)/'evidence'),'dialog_ids':[22],'messages':[[22,1]],**kw})
    def finish(self,plan):
        self.deliver.start('fixture',plan['token']);self.deliver.runs[self.entry['account_id']]['thread'].join(20)
        return self.deliver.status('fixture')

    def test_resume_verified_bytes_after_disconnect_new_budget(self):
        client=DownloadClient();client.fail_at=mr.CHUNK
        with self.assertRaises(ConnectionError):self.run_download(client)
        self.assertEqual(mr.summary(self.entry)['saved_bytes'],mr.CHUNK)
        client.fail_at=None;path=self.run_download(client,'second-batch-media')
        self.assertEqual(client.offsets,[0,mr.CHUNK]);self.assertEqual(Path(path).read_bytes(),client.content)
        self.assertEqual(mr.summary(self.entry)['files'],0);self.assertEqual(client.closed,2)

    def test_damaged_prefix_and_uncommitted_tail_not_reused(self):
        client=DownloadClient();client.fail_at=mr.CHUNK*2
        with self.assertRaises(ConnectionError):self.run_download(client)
        part=next(mr.root_for(self.entry).glob('*.part'))
        with part.open('r+b') as f:f.seek(mr.CHUNK);f.write(b'CORRUPT');f.seek(0,2);f.write(b'UNCOMMITTED')
        client.fail_at=None;path=self.run_download(client)
        self.assertEqual(client.offsets[-1],mr.CHUNK);self.assertEqual(Path(path).read_bytes(),client.content)

    def test_file_reference_refresh_and_replaced_media_refused(self):
        client=DownloadClient();client.expired=True
        path=self.run_download(client);self.assertEqual(Path(path).read_bytes(),client.content);self.assertEqual(client.refreshes,1)
        client=DownloadClient();client.expired=True;client.replacement=document(identity=100)
        with self.assertRaisesRegex(ValueError,'附件已变更'):self.run_download(client,'another')
        self.assertFalse(self.path('another.pdf').exists())

    def test_account_scoped_partial_and_size_limit(self):
        client=DownloadClient();client.fail_at=mr.CHUNK
        with self.assertRaises(ConnectionError):self.run_download(client)
        tm.create_case('other-case');other=iso.create_account('other-case','other');entry=iso.lookup(other['account_id'])
        self.assertEqual(mr.summary(entry)['files'],0)
        policy.save(self.entry,{'file_mb':1,'reserve_mb':0})
        client.fail_at=None
        with self.assertRaises(policy.StoragePolicyLimit):self.run_download(client)
        self.assertFalse(self.path('media.pdf').exists());self.assertEqual(client.offsets,[0])

    def test_process_kill_leaves_a_durable_resumable_prefix(self):
        config={k:getattr(tm,k) for k in ('WORK','ACCOUNTS_DIR','_REGISTRY_PATH','_CASES_PATH')}
        ready=self.root/'ready'
        code='''import asyncio,json,sys
from pathlib import Path
from apkfx import telegram_mgr as tm,storage_policy as policy,account_isolation as iso
from test_delivery_resume import DownloadClient,document
for key,value in json.loads(sys.argv[1]).items():setattr(tm,key,value)
class Slow(DownloadClient):
 def iter_download(self,*a,**kw):
  async def chunks():
   yield self.content[:524288]
   Path(sys.argv[2]).write_text('ready')
   await asyncio.sleep(300)
  return chunks()
entry=iso.lookup('fixture')
asyncio.run(policy.Budget(entry).download(Slow(),document(),iso.root_for(entry)/'killed'))
'''
        child=subprocess.Popen([sys.executable,'-c',code,json.dumps(config),str(ready)],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        try:
            deadline=time.monotonic()+15
            while not ready.exists() and child.poll() is None and time.monotonic()<deadline:time.sleep(.05)
            self.assertTrue(ready.exists())
        finally:
            if child.poll() is None:child.kill()
            child.communicate(timeout=10)
        client=DownloadClient();path=self.run_download(client)
        self.assertEqual(client.offsets,[mr.CHUNK]);self.assertEqual(Path(path).read_bytes(),client.content)

    def test_bad_checkpoint_owner_is_preserved_and_rejected(self):
        client=DownloadClient();client.fail_at=mr.CHUNK
        with self.assertRaises(ConnectionError):self.run_download(client)
        meta=next(mr.root_for(self.entry).glob('*.json'));row=json.loads(meta.read_bytes());row['account_id']='foreign'
        tm._write_json_atomic(str(meta),row);before=meta.read_bytes()
        with self.assertRaisesRegex(ValueError,'归属'):self.run_download(client)
        self.assertEqual(meta.read_bytes(),before)

    def test_cdn_uses_full_download_without_mixing_chunks(self):
        from telethon.client.downloads import _CdnRedirect
        class Cdn(DownloadClient):
            def iter_download(self,*args,**kwargs):
                async def chunks():
                    raise _CdnRedirect(None)
                    yield b''
                return chunks()
            async def download_media(self,message,file):file.write(self.content)
        client=Cdn();budget=policy.Budget(self.entry)
        path=asyncio.run(budget.download(client,document(),self.path('cdn')))
        self.assertEqual(Path(path).read_bytes(),client.content)
        self.assertEqual(budget.receipts[path]['fallback'],'cdn_full_download');self.assertEqual(mr.summary(self.entry)['files'],0)

    def test_photo_download_uses_declared_variant_dimensions(self):
        client=DownloadClient()
        photo=types.Photo(id=10,access_hash=20,file_reference=b'p',date=datetime.now(timezone.utc),dc_id=2,
            sizes=[types.PhotoSize(type='x',w=100,h=200,size=len(client.content))])
        path=asyncio.run(policy.Budget(self.entry).download(client,photo,self.path('photo'),kind='photo'))
        self.assertEqual(Path(path).read_bytes(),client.content);self.assertTrue(path.endswith('.jpg'))

    def test_folder_subset_raw_fields_html_escaped_and_offline_signature(self):
        self.acquire();before={str(p):tm._sha256_file(str(p)) for p in (iso.root_for(self.entry)/'acquisitions').rglob('*') if p.is_file()}
        plan=self.preview();self.assertEqual(plan['messages'],1);self.assertEqual(plan['attachments'],1)
        result=self.finish(plan);self.assertEqual(result['state'],'done',result)
        root=Path(result['target']);self.assertFalse((root/'INCOMPLETE.txt').exists())
        rows=[json.loads(l) for l in (root/'records.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual(rows[0]['message']['id'],1);self.assertIn('raw_record',rows[0])
        page=(root/'pages/messages-1.html').read_text(encoding='utf-8');self.assertNotIn('<script>',page);self.assertIn('&lt;script&gt;',page)
        for p in root.rglob('*'):
            self.assertFalse(p.suffix in ('.session','.dpapi','.zip'))
            if p.is_file():self.assertNotIn(b'OUTSIDE-SELECTED-SCOPE',p.read_bytes())
        proc=subprocess.run([sys.executable,str(root/'verify.py'),'--trusted-key-sha256',result['public_key_sha256']],capture_output=True,text=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        for path,digest in before.items():self.assertEqual(tm._sha256_file(path),digest)
        (root/'messages.jsonl').write_bytes(b'tampered')
        proc=subprocess.run([sys.executable,str(root/'verify.py'),'--trusted-key-sha256',result['public_key_sha256']],capture_output=True)
        self.assertNotEqual(proc.returncode,0)

    def test_preview_stale_source_and_foreign_token_are_rejected(self):
        self.acquire();plan=self.preview();tm.create_case('other');other=iso.create_account('other','other')
        with self.assertRaises(ValueError):self.deliver.start(other['account_id'],plan['token'])
        self.fake.add(1);asyncio.run(tm._acquire('fixture',ws.selection([22],{},False),'synthetic',threading.Event()))
        result=self.finish(plan);self.assertEqual(result['state'],'error');self.assertIn('来源发生变化',result['message'])
        self.assertFalse(Path(plan['target']).exists())

    def test_output_rejects_existing_and_inside_case(self):
        self.acquire()
        with self.assertRaises(ValueError):self.preview(target=self.output.name)
        with self.assertRaises(ValueError):self.preview(target=str(iso.root_for(self.entry)/'export'))
        with self.assertRaises(ValueError):delivery.scope({'date_from':'2026-10-06','date_to':'2026-10-01'})
        with self.assertRaises(ValueError):delivery.scope({'date_from':'not-a-date'})

    def test_corrupted_original_refused_and_missing_media_reported(self):
        self.acquire();path=next((iso.root_for(self.entry)/'acquisitions').glob('*/result.json'))
        data=json.loads(path.read_bytes());media=data['dialogs'][0]['messages'][0]['media_file']
        iso.owned_file(self.entry,tm._resolve_archive_reference(media)).unlink()
        plan=self.preview();self.assertEqual(plan['attachments'],0);self.assertGreater(plan['gaps'],0)
        path.write_bytes(b'{}')
        with self.assertRaises(ValueError):self.preview()

    def test_restart_does_not_report_incomplete_delivery_as_done(self):
        tm._write_json_atomic(str(delivery.state_path(self.entry)),{'state':'copying','account_id':self.entry['account_id']})
        self.assertEqual(self.deliver.status('fixture')['state'],'interrupted')

    def test_cancelled_folder_has_marker_and_no_final_manifest(self):
        self.acquire();plan=self.preview();original=delivery.collect;entered=threading.Event();proceed=threading.Event()
        def waiting(*args):
            result=original(*args);entered.set();proceed.wait(10);return result
        with patch.object(delivery,'collect',side_effect=waiting):
            self.deliver.start('fixture',plan['token']);self.assertTrue(entered.wait(5))
            self.assertTrue(delivery.busy(self.entry));self.deliver.runs[self.entry['account_id']]['stop'].set();proceed.set()
            self.deliver.runs[self.entry['account_id']]['thread'].join(10)
        result=self.deliver.status('fixture');self.assertEqual(result['state'],'cancelled',result)
        root=Path(plan['target']);self.assertTrue((root/'INCOMPLETE.txt').exists());self.assertFalse((root/'manifest.json').exists())
        self.assertFalse(delivery.busy(self.entry))

    def test_disk_full_before_start_creates_no_partial_folder(self):
        self.acquire();plan=self.preview()
        with patch.object(delivery.shutil,'disk_usage',return_value=SimpleNamespace(free=0)):
            result=self.finish(plan)
        self.assertEqual(result['state'],'error');self.assertFalse(Path(plan['target']).exists())

    def test_health_stale_credential_wait_and_space(self):
        self.assertEqual(task_health.assess({'state':'listening','next_at':100},now=1000)['state'],'stale')
        self.assertEqual(task_health.assess({'state':'error','error_type':'AuthKeyUnregisteredError'})['action'],'account')
        self.assertEqual(task_health.assess({'state':'retrying','next_at':1050},now=1000)['retry_after_seconds'],50)
        self.assertEqual(task_health.assess({'state':'error','error':'磁盘空间不足'})['action'],'storage')
