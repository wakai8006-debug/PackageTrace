import asyncio
import copy
import hashlib
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
import test_tg_workspace as base
from apkfx import telegram_mgr as tm, tg_workspace as ws, tg_quality as quality


class QualityTests(unittest.TestCase):
    setUp=base.WorkspaceTests.setUp
    tearDown=base.WorkspaceTests.tearDown
    files=base.WorkspaceTests.files
    wait=base.WorkspaceTests.wait
    start=base.WorkspaceTests.start
    def acquire(self, **kw):
        opts=ws.selection([22],{},False);opts.update(kw)
        return asyncio.run(tm._acquire('fixture',opts,'quality-fixture',threading.Event()))

    def test_history_fills_visible_gap_and_retains_edit_and_unreturned_original(self):
        self.fake.add(5)
        initial=self.acquire(resume_from_cursor=False,msg_limit=2)
        root=quality.batch_root('fixture',initial['acquisition_id'])
        original={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}
        self.fake.messages[4].message='修改后的消息'
        self.fake.messages=[m for m in self.fake.messages if m.id!=4]
        self.start(mode='history');state=self.wait()
        self.assertEqual(state['state'],'done',state)
        self.assertEqual(state['review_checkpoints'],{'22':5})
        report=quality.report('fixture',state['last_acquisition_id'])
        observed={(o['message_id'],o['kind']) for o in report['observations']}
        self.assertTrue({(1,'newly_observed'),(5,'edited'),(4,'not_returned')}<=observed)
        data=tm.acquisition_data('fixture')['dialogs'][0]['messages']
        self.assertEqual(next(m for m in data if m['id']==5)['text'],'修改后的消息')
        self.assertEqual(next(m for m in data if m['id']==5)['versions'][0]['text'],'合成消息 5')
        self.assertTrue(any(m['id']==4 for m in data))
        self.assertTrue(all(hashlib.sha256(p.read_bytes()).hexdigest()==h for p,h in original.items()))
        self.assertTrue(quality.verify('fixture',state['last_acquisition_id'])['valid'])

    def test_numeric_gaps_do_not_invent_missing_messages(self):
        self.fake.add(7);self.fake.messages=[m for m in self.fake.messages if m.id in (2,7)]
        self.start(mode='history');state=self.wait()
        report=quality.report('fixture',state['last_acquisition_id'])
        self.assertFalse(any(o['kind']=='not_returned' for o in report['observations']))
        self.assertEqual(report['dialogs'][0]['messages'],2)

    def test_media_retry_only_missing_preserves_original_files_and_handles_unreturned(self):
        self.fake.add(3,media=True)
        self.acquire(media_types=['photo'])
        data=tm.acquisition_data('fixture')['dialogs'][0]['messages']
        Path(tm._resolve_archive_reference(data[1]['media_file'])).unlink()
        self.fake.messages=[m for m in self.fake.messages if m.id!=3]
        Path(tm._resolve_archive_reference(data[2]['media_file'])).unlink()
        self.fake.downloads.clear()
        self.start(mode='media_retry');state=self.wait()
        self.assertEqual(state['state'],'done',state)
        self.assertEqual(self.fake.downloads,[2])
        report=quality.report('fixture',state['last_acquisition_id'])
        self.assertTrue(any(o['message_id']==3 and o['kind']=='not_returned' for o in report['observations']))
        self.assertEqual(report['assessment'],'needs_review')

    def test_history_is_bounded_and_resumes_after_interruption(self):
        self.fake.add(605)
        original=tm.start_acquisition
        calls=[]
        def start(name,opts,**kwargs):
            calls.append(copy.deepcopy(opts))
            if len(calls)==2: raise ValueError('synthetic interruption')
            return original(name,opts,**kwargs)
        with patch.object(tm,'start_acquisition',side_effect=start):
            self.start(mode='history');state=self.wait()
        self.assertEqual(state['state'],'error')
        self.assertEqual(state['review_checkpoints']['22'],500)
        self.fake.add(2)
        self.start(mode='history');state=self.wait()
        self.assertEqual(state['review_checkpoints']['22'],605)
        self.assertEqual(tm.acquisition_data('fixture')['stats']['messages'],605)
        self.assertEqual(state['checkpoints']['22'],0)

    def test_transient_failure_retries_without_advancing_and_credentials_do_not_retry(self):
        self.fake.add(3);original=ws.remote_heads;calls=[]
        async def head(name,ids):
            calls.append(1)
            if len(calls)==1: raise ConnectionError('synthetic disconnect')
            return await original(name,ids)
        with patch.object(ws,'remote_heads',side_effect=head),patch.object(ws,'retry_delay',return_value=.01):
            self.start(retry_limit=3);state=self.wait()
        self.assertEqual(state['state'],'done',state)
        self.assertEqual(state['checkpoints']['22'],3)
        with patch.object(ws,'remote_heads',side_effect=ValueError('invalid authorization')) as heads:
            self.start(retry_limit=3);state=self.wait()
            self.assertEqual(heads.call_count,1)
        self.assertEqual(state['state'],'error')
        self.assertEqual(state['checkpoints']['22'],3)

    def test_disk_full_pauses_and_hash_verifier_detects_tampering_without_reseal(self):
        self.fake.add(1);row=self.acquire()
        root=quality.batch_root('fixture',row['acquisition_id'])
        self.assertTrue(quality.verify('fixture',row['acquisition_id'])['valid'])
        (root/'result.json').write_text('{}')
        checked=quality.verify('fixture',row['acquisition_id'])
        self.assertFalse(checked['valid']);self.assertTrue(any('result.json' in e for e in checked['errors']))
        from types import SimpleNamespace
        with patch.object(ws.shutil,'disk_usage',return_value=SimpleNamespace(free=0)):
            self.start();state=self.wait()
        self.assertEqual(state['state'],'error');self.assertIn('空间不足',state['message'])

    def test_verifier_rejects_paths_outside_batch(self):
        self.fake.add(1);row=self.acquire();root=quality.batch_root('fixture',row['acquisition_id'])
        p=root/'manifest.json';manifest=tm._read_json(str(p),{})
        manifest['files']['../../credentials/secret']='a'*64
        tm._write_json_atomic(str(p),manifest)
        result=quality.verify('fixture',row['acquisition_id'])
        self.assertFalse(result['valid']);self.assertTrue(any('越界' in e for e in result['errors']))

    def test_same_second_and_clock_rollback_keep_newest_observation_first(self):
        self.fake.add(1)
        with patch.object(tm,'_now',return_value='2026-10-04T12:00:00+0800'):
            first=self.acquire()
            self.fake.messages[0].message='第二次观察'
            second=self.acquire(review_mode='history')
        with patch.object(tm,'_now',return_value='2026-10-04T11:00:00+0800'):
            self.fake.messages[0].message='时钟回拨后的观察'
            third=self.acquire(review_mode='history')
        rows=tm.list_acquisitions('fixture')
        self.assertEqual([r['acquisition_id'] for r in rows],[third['acquisition_id'],second['acquisition_id'],first['acquisition_id']])
        m=tm.acquisition_data('fixture')['dialogs'][0]['messages'][0]
        self.assertEqual(m['text'],'时钟回拨后的观察');self.assertEqual(len(m['versions']),2)
