"""Synthetic Telegram only: memory previews, exact batch provenance, queue leases."""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest

import test_tg_workspace as fixture
from apkfx import telegram_mgr as tm, account_isolation as iso, tg_workspace as ws
from apkfx import live_evidence as live, task_scheduler as scheduler, tg_quality as quality
from unittest.mock import AsyncMock, patch


class LiveTaskTests(unittest.TestCase):
    setUp = fixture.WorkspaceTests.setUp
    tearDown = fixture.WorkspaceTests.tearDown
    files = fixture.WorkspaceTests.files

    def collect(self, selection):
        job = tm.start_acquisition('fixture',selection)
        deadline = time.monotonic()+10
        while job['status'] in ('queued','running') and time.monotonic()<deadline:
            time.sleep(.03);job=tm.get_job(job['job_id'])
        self.assertEqual(job['status'],'done',job.get('error'))
        return job

    def test_preview_actual_neighbors_with_id_gaps_and_no_writes(self):
        self.fake.add(10,media=True)
        self.fake.messages=[m for m in self.fake.messages if m.id not in (4,6)]
        before=self.files()
        result=asyncio.run(live.preview_selection('fixture',{'dialog_id':22,'message_ids':[5,5],'before':2,'after':2}))
        self.assertEqual(result['selection']['message_ids'],{'22':[2,3,5,7,8]})
        self.assertEqual(before,self.files());self.assertEqual(self.fake.downloads,[])

    def test_saved_status_edited_message_exact_old_batch_and_cursor_unchanged(self):
        self.fake.add(5,media=True)
        opts=asyncio.run(live.preview_selection('fixture',{'dialog_id':22,'message_ids':[3],'before':1,'after':1}))['selection']
        self.collect(opts)
        old=tm.list_acquisitions('fixture')[0]['acquisition_id']
        status=asyncio.run(ws.online_messages('fixture',22))
        self.assertEqual({m['id']:m['local']['state'] for m in status['items']},{1:'unsaved',2:'media_pending',3:'media_pending',4:'media_pending',5:'unsaved'})
        self.fake.messages[2].message='修改后的合成内容'
        changed=asyncio.run(ws.online_messages('fixture',22))['items'][2]
        self.assertEqual(changed['local']['state'],'changed')
        self.collect(opts)
        original=tm.acquisition_message_context('fixture',22,3,before=0,after=0,acquisition_id=old)
        self.assertEqual(len(original['dialog']['messages']),1)
        self.assertEqual(original['dialog']['messages'][0]['text'],'合成消息 3')
        latest=tm.acquisition_message_context('fixture',22,3,before=0,after=0)
        self.assertEqual(latest['dialog']['messages'][0]['text'],'修改后的合成内容')
        self.assertEqual(self.manager.status('fixture').get('checkpoints'),{})

    def test_media_file_status_no_false_hash_verification(self):
        self.fake.add(1,media=True)
        opts=asyncio.run(live.preview_selection('fixture',{'dialog_id':22,'message_ids':[1],'media':True}))['selection']
        self.collect(opts)
        message=asyncio.run(ws.online_messages('fixture',22))['items'][0]
        self.assertEqual(message['local']['state'],'sealed')
        self.assertEqual(message['local']['media_state'],'present_unverified')
        old=tm.acquisition_data('fixture')['dialogs'][0]['messages'][0]
        Path(tm._resolve_archive_reference(old['media_file'])).unlink()
        self.assertEqual(asyncio.run(ws.online_messages('fixture',22))['items'][0]['local']['state'],'media_pending')

    def test_no_cross_case_correspondence(self):
        self.fake.add(1)
        self.collect(ws.selection([22],{},False))
        other=tm._account_entry_or_create('other',case_id='other-case')
        status=live.correspondence(other['name'],22,[tm._message_to_evidence(self.fake.messages[0])])
        self.assertEqual(status[1]['state'],'unsaved');self.assertEqual(status[1]['sources'],[])

    def test_correspondence_rejects_batch_id_directory_mismatch(self):
        self.fake.add(1);self.collect(ws.selection([22],{},False))
        row=tm.list_acquisitions('fixture')[0]
        path=Path(tm._resolve_archive_reference(row['result']))
        value=tm._read_json(str(path),{});value['acquisition_id']='wrong-directory'
        tm._write_json_atomic(str(path),value)
        with self.assertRaisesRegex(ValueError,'目录与批次'):
            live.correspondence('fixture',22,[tm._message_to_evidence(self.fake.messages[0])])

    def test_real_client_uses_scheduled_lease_without_double_lock_and_cleans_failure(self):
        from telethon import TelegramClient
        cls=iso.client_class()
        client=cls(iso.make_session(self.entry,readonly=True),123,'a'*32)
        client._account_entry=self.entry
        async def exercise():
            async with scheduler.lease(self.entry):
                await asyncio.wait_for(client.connect(),1)
                await client.disconnect()
                self.assertTrue(iso.lock_for(self.entry).locked(),'scheduler owns lease until work ends')
            self.assertFalse(iso.lock_for(self.entry).locked())
        with patch.object(TelegramClient,'connect',new=AsyncMock()),patch.object(TelegramClient,'is_user_authorized',new=AsyncMock(return_value=False)),patch.object(TelegramClient,'_disconnect_coro',new=AsyncMock()):
            asyncio.run(exercise())
        async def failing():
            async with scheduler.lease(self.entry):await client.connect()
        with patch.object(TelegramClient,'connect',new=AsyncMock(side_effect=ConnectionError('synthetic'))),patch.object(TelegramClient,'_disconnect_coro',new=AsyncMock()) as disconnect:
            with self.assertRaises(ConnectionError):asyncio.run(failing())
            disconnect.assert_awaited_once()
            self.assertFalse(iso.lock_for(self.entry).locked())

    def test_message_disappearing_after_preview_reported_not_silently_complete(self):
        self.fake.add(5)
        result=asyncio.run(live.preview_selection('fixture',{'dialog_id':22,'message_ids':[3],'before':1,'after':1}))
        self.fake.messages=[m for m in self.fake.messages if m.id!=3]
        job=self.collect(result['selection'])
        report=quality.report('fixture',job['acquisition_id'])
        self.assertEqual(report['assessment'],'needs_review')
        self.assertTrue(any(o['message_id']==3 and o['kind']=='not_returned' for o in report['observations']))

    def test_context_and_selection_limits(self):
        self.fake.add(1)
        for payload in ({'message_ids':[]},{'message_ids':list(range(1,22))},{'message_ids':[1],'after':11}):
            with self.assertRaises(ValueError):asyncio.run(live.preview_selection('fixture',{'dialog_id':22,**payload}))

    def test_identity_fifo_cancel_and_unrelated_identity_progress(self):
        self.entry['telegram_user_id']='42';tm._update_account('fixture',self.entry)
        linked=tm._account_entry_or_create('linked',case_id='other-case')
        linked.update(identity_id=self.entry['account_id'],telegram_user_id='42');tm._update_account('linked',linked)
        other=tm._account_entry_or_create('independent',case_id='third-case')
        scheduler.configure({'parallel':2})
        async def exercise():
            entered=[];release=asyncio.Event();cancel=threading.Event();reasons=[]
            async def first():
                async with scheduler.lease(self.entry):
                    self.assertTrue(scheduler.owns(self.entry));entered.append('first');await release.wait()
            async def second():
                async with scheduler.lease(linked,cancel=cancel,on_wait=reasons.append):entered.append('cancelled-never-runs')
            async def third():
                async with scheduler.lease(linked):entered.append('third')
            a=asyncio.create_task(first());await asyncio.sleep(.06)
            b=asyncio.create_task(second());await asyncio.sleep(.06)
            c=asyncio.create_task(third());await asyncio.sleep(.06)
            async with scheduler.lease(other):entered.append('independent')
            self.assertEqual(entered,['first','independent']);self.assertTrue(reasons)
            cancel.set()
            with self.assertRaises(tm.AcquisitionCancelled):await b
            release.set();await asyncio.gather(a,c)
            self.assertEqual(entered,['first','independent','third'])
            self.assertEqual(scheduler.snapshot()['items'],[])
        asyncio.run(exercise())

    def test_parallel_limit_and_exception_release(self):
        scheduler.configure({'parallel':2})
        entries=[tm._account_entry_or_create('parallel'+str(i),case_id='case'+str(i)) for i in range(5)]
        async def exercise():
            count=0;peak=0
            async def run(entry):
                nonlocal count,peak
                async with scheduler.lease(entry):
                    count+=1;peak=max(peak,count)
                    await asyncio.sleep(.08);count-=1
            await asyncio.gather(*(run(e) for e in entries))
            self.assertEqual(peak,2)
            with self.assertRaisesRegex(RuntimeError,'synthetic'):
                async with scheduler.lease(self.entry):raise RuntimeError('synthetic')
            self.assertEqual(scheduler.snapshot()['items'],[])
            self.assertFalse(iso.lock_for(self.entry).locked())
        asyncio.run(exercise())

    def test_real_process_crash_releases_identity_and_slot(self):
        scheduler.configure({'parallel':1})
        script="""import asyncio,sys
from apkfx import account_isolation as iso, task_scheduler as q
async def run():
 async with q.lease(iso.lookup('fixture')):
  print('held',flush=True)
  sys.stdin.readline()
asyncio.run(run())
"""
        env={**os.environ,'PACKAGETRACE_TG_DATA':str(self.root)}
        child=subprocess.Popen([sys.executable,'-X','utf8','-c',script],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                               text=True,env=env,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        try:
            # A bounded reader prevents a broken child from blocking the suite.
            lines=[];reader=threading.Thread(target=lambda:lines.append(child.stdout.readline()),daemon=True);reader.start();reader.join(10)
            self.assertEqual(lines,['held\n'])
            self.assertTrue(iso.lock_for(self.entry).locked())
            self.assertEqual(len(scheduler.snapshot()['items']),1)
            child.kill();child.wait(5)
            async def claim():
                async with scheduler.lease(self.entry):return True
            self.assertTrue(asyncio.run(asyncio.wait_for(claim(),3)))
            self.assertEqual(scheduler.snapshot()['items'],[])
        finally:
            if child.poll() is None:child.kill();child.wait(5)
            for stream in (child.stdin,child.stdout,child.stderr):stream.close()
