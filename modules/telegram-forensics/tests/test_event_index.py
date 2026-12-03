"""Synthetic updates only. No Telegram server or real account is used."""
import asyncio
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import threading
import time
import unittest
import os
import subprocess
import sys
from unittest.mock import patch
from types import SimpleNamespace

from telethon.tl import types,functions
import test_tg_workspace as fixture
from apkfx import telegram_mgr as tm,account_isolation as iso,tg_workspace as ws
from apkfx import message_index as idx,event_retention as ev

NOW=datetime(2026,10,5,tzinfo=timezone.utc)
def state(pts):return types.updates.State(pts=pts,qts=0,date=NOW,seq=pts,unread_count=0)
def difference(pts,messages=None,updates=None):
    return types.updates.Difference(new_messages=messages or [],new_encrypted_messages=[],other_updates=updates or [],chats=[],users=[],state=state(pts))


class UpdateClient(fixture.FakeTelegram):
    def __init__(self):
        super().__init__();self.responses=[];self.requests=[];self.all_dialogs=[self.dialog]
    async def __call__(self,request):
        self.requests.append(request)
        if isinstance(request,functions.updates.GetStateRequest):return state(10)
        if isinstance(request,functions.channels.GetFullChannelRequest):return SimpleNamespace(full_chat=SimpleNamespace(pts=10))
        value=self.responses.pop(0) if self.responses else types.updates.DifferenceEmpty(date=NOW,seq=10)
        if isinstance(value,BaseException):raise value
        return value
    async def iter_dialogs(self,limit=None):
        for dialog in self.all_dialogs:yield dialog


class EventIndexTests(unittest.TestCase):
    files=fixture.WorkspaceTests.files
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.fake=UpdateClient();self.retention=ev.RetentionManager()
    def tearDown(self):
        self.retention.shutdown();idx.shutdown();fixture.WorkspaceTests.tearDown(self)
    def cfg(self,entry=None,ids=None,cursors=None):
        entry=entry or self.entry
        row={'account_id':entry['account_id'],'case_id':entry['case_id'],'identity_id':iso.identity_id(entry),
             'scope_id':'synthetic-scope','dialog_ids':ids or [22],'interval':10,'cursors':cursors or {},'state':'queued','next_at':0}
        self.retention.active[entry['account_id']]=row
        return row
    def cycle(self):
        for cfg in self.retention.active.values():cfg['next_at']=0
        asyncio.run(self.retention.cycle(iso.identity_id(self.entry),threading.Event()))
    def acquire(self,count=3):
        self.fake.add(count)
        return asyncio.run(tm._acquire('fixture',ws.selection([22],{},False),'synthetic',threading.Event()))
    def event(self,kind,mid,text='',pts=1):
        return {'kind':kind,'dialog_id':22,'dialog_name':'合成聊天','message_id':mid,'message':{'id':mid,'date':NOW.isoformat(),'text':text},'event_id':f'{kind}-{mid}-{pts}'}

    def test_live_still_has_no_index_or_event_writes(self):
        self.fake.add(10);before=self.files();asyncio.run(ws.online_messages('fixture',22))
        self.assertEqual(before,self.files());self.assertFalse(idx.path_for(self.entry).exists())

    def test_index_search_pagination_dates_literal_query_and_reply(self):
        self.fake.add(130);self.fake.messages[80].message='客服收款地址abc_%'
        self.fake.messages[80].reply_to=types.MessageReplyHeader(reply_to_msg_id=3)
        self.acquire(0);original={k:v for k,v in self.files().items() if '/acquisitions/' in k}
        result=idx.rebuild('fixture');self.assertEqual(result['messages'],130)
        one=idx.search('fixture');two=idx.search('fixture',cursor=one['cursor']);three=idx.search('fixture',cursor=two['cursor'])
        self.assertEqual([len(r['items']) for r in (one,two,three)],[60,60,10])
        self.assertEqual(len({m['message_id'] for r in (one,two,three) for m in r['items']}),130)
        self.assertEqual(idx.search('fixture',q='客服收款')['items'][0]['message_id'],81)
        self.assertEqual(idx.search('fixture',q='_%')['items'][0]['message_id'],81)
        self.assertEqual(idx.search('fixture',date_from='2026-10-04T00:00:00Z')['items'],[])
        detail=idx.detail('fixture',22,81);self.assertEqual(detail['message']['reply_to_msg_id'],3)
        self.assertEqual(len(detail['versions']),1)
        self.assertTrue(all(self.files()[k]==v for k,v in original.items()))

    def test_index_account_owner_and_cursor_isolation(self):
        self.acquire(65);idx.rebuild('fixture');cursor=idx.search('fixture')['cursor']
        tm.create_case('other-case');other=iso.create_account('other-case','另一个账号');aid=other['account_id'];entry=iso.lookup(aid)
        idx.rebuild(aid)
        with self.assertRaises(ValueError):idx.search(aid,cursor=cursor)
        target=idx.path_for(entry);target.write_bytes(idx.path_for(self.entry).read_bytes())
        with self.assertRaises(ValueError):idx.search(aid)
        self.assertFalse(idx.status(aid)['available'])

    def test_new_seal_updates_existing_index_only(self):
        self.acquire(2);self.assertFalse(idx.path_for(self.entry).exists());idx.rebuild('fixture')
        self.acquire(1);self.assertEqual(idx.status('fixture')['messages'],3)
        with patch.object(idx,'ingest_file',side_effect=OSError('synthetic index full')):
            out=self.acquire(1);self.assertEqual(out['status'],'done')
        self.assertEqual(idx.status('fixture')['state'],'error')
        idx.rebuild('fixture');self.assertEqual(idx.status('fixture')['messages'],4)
        self.assertFalse(idx.error_path(self.entry).exists())

    def test_rebuild_recovers_corruption_and_keeps_originals(self):
        self.acquire(3);idx.rebuild('fixture');path=idx.path_for(self.entry);path.write_bytes(b'broken sqlite')
        self.assertFalse(idx.status('fixture')['available']);idx.rebuild('fixture',reset=True)
        self.assertEqual(idx.status('fixture')['messages'],3)
        before=path.read_bytes()
        with patch.object(idx,'ingest',side_effect=OSError('synthetic interrupted rebuild')):
            with self.assertRaises(OSError):idx.rebuild('fixture',reset=True)
        self.assertEqual(path.read_bytes(),before)
        self.assertFalse(list(path.parent.glob('*.building.sqlite3')))

    def test_version_rebuild_orders_events_and_retains_predelete_body(self):
        cfg=self.cfg()
        for pts,kind,body in ((11,'new','原内容'),(12,'edit','编辑内容'),(13,'delete','')):
            self.retention.commit(self.entry['account_id'],'common',{'pts':pts-1},{'pts':pts},[self.event(kind,1,body,pts)])
        self.assertTrue(idx.detail('fixture',22,1)['deleted']);self.assertEqual(idx.detail('fixture',22,1)['message']['text'],'编辑内容')
        idx.rebuild('fixture',reset=True);detail=idx.detail('fixture',22,1)
        self.assertEqual(detail['message']['text'],'编辑内容');self.assertEqual(len(detail['versions']),3)
        self.assertTrue(detail['deleted']);self.assertEqual(idx.search('fixture',q='编辑内容')['items'][0]['message_id'],1)

    def test_seal_failure_and_checkpoint_failure_never_advance_cursor(self):
        self.cfg(cursors={'common':{'pts':10}});aid=self.entry['account_id'];events=[self.event('new',1,'正文')]
        with patch.object(ev,'seal',side_effect=OSError('synthetic full disk')):
            with self.assertRaises(OSError):self.retention.commit(aid,'common',{'pts':10},{'pts':11},events)
        self.assertEqual(self.retention.active[aid]['cursors']['common']['pts'],10)
        original=tm._write_json_atomic
        def fail_checkpoint(path,data):
            if Path(path)==ev.config_path(self.entry):raise OSError('synthetic checkpoint crash')
            return original(path,data)
        with patch.object(tm,'_write_json_atomic',side_effect=fail_checkpoint):
            with self.assertRaises(OSError):self.retention.commit(aid,'common',{'pts':10},{'pts':11},events)
        self.assertEqual(self.retention.active[aid]['cursors']['common']['pts'],10)
        before={str(p):p.read_bytes() for p in (iso.root_for(self.entry)/'events').rglob('*.json')}
        self.retention.commit(aid,'common',{'pts':10},{'pts':11},events)
        self.assertEqual(self.retention.active[aid]['cursors']['common']['pts'],11)
        self.assertTrue(all(Path(k).read_bytes()==v for k,v in before.items()))
        self.assertEqual(len(list((iso.root_for(self.entry)/'events').glob('*/manifest.json'))),1)
        self.assertEqual(len(idx.detail('fixture',22,1)['versions']),1)

    def test_signature_tampering_is_detected_and_no_rewrite_on_retry(self):
        cfg=self.cfg();events=[self.event('new',1,'记录')]
        bid=ev.seal(self.entry,cfg,None,{'pts':1},events,'common');self.assertTrue(ev.verify('fixture',bid)['valid'])
        file=ev.batch_path(self.entry,bid)/'records.json';file.write_text('{}',encoding='utf-8')
        self.assertFalse(ev.verify('fixture',bid)['valid'])
        with self.assertRaises(ValueError):ev.seal(self.entry,cfg,None,{'pts':1},events,'common')
        self.assertEqual(file.read_text(), '{}')
        with self.assertRaises(ValueError):idx.rebuild('fixture',reset=True)

    def test_process_death_between_seal_and_checkpoint_is_replayed_once(self):
        cfg=self.cfg(cursors={'common':{'pts':10}});aid=self.entry['account_id'];self.retention.update(aid)
        script='''import os
from pathlib import Path
from apkfx import event_retention as ev,telegram_mgr as tm,account_isolation as iso
entry=iso.lookup('fixture');manager=ev.RetentionManager();manager.active[entry['account_id']]=ev.read_config(entry)
original=tm._write_json_atomic
def crash(path,data):
    if Path(path)==ev.config_path(entry):os._exit(76)
    return original(path,data)
tm._write_json_atomic=crash
manager.commit(entry['account_id'],'common',{'pts':10},{'pts':11},[{'kind':'new','dialog_id':22,'dialog_name':'synthetic','message_id':1,'message':{'id':1,'text':'durable'},'event_id':'process-event'}])
'''
        env={**os.environ,'PACKAGETRACE_TG_DATA':str(self.root)}
        child=subprocess.run([sys.executable,'-X','utf8','-c',script],env=env,capture_output=True,text=True,timeout=20)
        self.assertEqual(child.returncode,76,child.stderr)
        self.assertEqual(ev.read_config(self.entry)['cursors']['common']['pts'],10)
        manifests=list((iso.root_for(self.entry)/'events').glob('*/manifest.json'));self.assertEqual(len(manifests),1)
        data=json.loads((manifests[0].parent/'records.json').read_bytes())
        self.retention.commit(aid,'common',{'pts':10},{'pts':11},data['events'])
        self.assertEqual(len(list((iso.root_for(self.entry)/'events').glob('*/manifest.json'))),1)
        self.assertEqual(idx.detail('fixture',22,1)['message']['text'],'durable')

    def test_cross_process_index_build_lock_releases_after_process_exit(self):
        script='''import time
from apkfx import account_isolation as iso,message_index as idx
from apkfx.process_lock import ProcessMutex
lease=ProcessMutex(idx.path_for(iso.lookup('fixture')).with_suffix('.building.lock'));assert lease.acquire(False)
print('locked',flush=True);time.sleep(30)
'''
        child=subprocess.Popen([sys.executable,'-X','utf8','-c',script],env={**os.environ,'PACKAGETRACE_TG_DATA':str(self.root)},stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(),'locked');self.assertTrue(idx.building(self.entry))
            with self.assertRaises(ValueError):idx.start('fixture')
        finally:
            child.terminate();child.communicate(timeout=10)
        self.assertFalse(idx.building(self.entry));idx.start('fixture');idx.shutdown()
        self.assertEqual(idx.status('fixture')['state'],'done')

    def test_common_new_edit_delete_and_unrelated_messages_filtered(self):
        self.cfg();self.cycle();self.fake.add(1)
        foreign=types.Message(id=40,peer_id=types.PeerUser(99),date=NOW,message='FOREIGN SECRET')
        self.fake.responses=[difference(11,[self.fake.messages[0],foreign])];self.cycle()
        edited=types.Message(id=1,peer_id=types.PeerUser(22),date=NOW,message='编辑后')
        self.fake.responses=[difference(13,updates=[types.UpdateEditMessage(message=edited,pts=12,pts_count=1),types.UpdateDeleteMessages(messages=[1,999],pts=13,pts_count=2)])];self.cycle()
        detail=idx.detail('fixture',22,1);self.assertTrue(detail['deleted']);self.assertEqual(detail['message']['text'],'编辑后')
        text=''.join(p.read_text(encoding='utf-8') for p in (iso.root_for(self.entry)/'events').rglob('records.json'))
        self.assertNotIn('FOREIGN SECRET',text);self.assertIn('unattributed',text)
        # UUIDs, content hashes and timestamps may legitimately contain "999".
        # Assert the unassigned numeric ID is absent from structured fields.
        def values(value):
            if isinstance(value,dict):return any(values(v) for v in value.values())
            if isinstance(value,list):return any(values(v) for v in value)
            return value==999
        for path in (iso.root_for(self.entry)/'events').rglob('records.json'):
            self.assertFalse(values(json.loads(path.read_bytes())))
        self.assertEqual(self.fake.downloads,[]);self.assertEqual(self.fake.connected,0)

    def test_gap_is_sealed_without_cursor_advance_and_needs_explicit_reset(self):
        self.cfg();self.cycle();self.fake.responses=[types.updates.DifferenceTooLong(pts=999)]
        self.cycle();row=self.retention.status('fixture');self.assertTrue(row['needs_reset']);self.assertEqual(row['state'],'error')
        self.assertEqual(row['cursors']['common']['pts'],10)
        data=json.loads((ev.batch_path(self.entry,row['last_batch_id'])/'records.json').read_text(encoding='utf-8'))
        self.assertEqual(data['events'][0]['kind'],'gap')
        with self.assertRaises(ValueError):self.retention.start('fixture',{'dialog_ids':[22]})

    def test_network_retry_preserves_cursor_then_drains_slice(self):
        self.cfg();self.cycle();self.fake.responses=[ConnectionError('synthetic disconnect')];self.cycle()
        row=self.retention.status('fixture');self.assertEqual(row['state'],'retrying');self.assertEqual(row['cursors']['common']['pts'],10)
        self.fake.add(1)
        self.fake.responses=[types.updates.DifferenceSlice(new_messages=self.fake.messages,new_encrypted_messages=[],other_updates=[],chats=[],users=[],intermediate_state=state(11))]
        self.cycle();row=self.retention.status('fixture');self.assertLess(row['next_at']-time.time(),1)
        self.assertEqual(row['cursors']['common']['pts'],11)

    def test_unwritable_status_still_stops_in_memory_without_advancing(self):
        self.cfg(cursors={'common':{'pts':10}})
        with patch.object(tm,'_write_json_atomic',side_effect=OSError('synthetic disk full')):
            self.retention.failed(self.entry['account_id'],OSError('synthetic disk full'))
        row=self.retention.status('fixture');self.assertEqual(row['state'],'error')
        self.assertEqual(row['cursors']['common']['pts'],10);self.assertFalse(self.retention.busy())

    def test_channel_has_own_cursor_and_unambiguous_deletion(self):
        cid=-1000000000077
        self.fake.all_dialogs=[SimpleNamespace(id=cid,name='合成频道',is_channel=True,input_entity=types.InputChannel(77,1))]
        self.cfg(ids=[cid]);self.cycle()
        message=types.Message(id=5,peer_id=types.PeerChannel(77),date=NOW,message='频道消息')
        self.fake.responses=[types.updates.ChannelDifference(pts=12,new_messages=[message],other_updates=[types.UpdateDeleteChannelMessages(channel_id=77,messages=[5],pts=12,pts_count=1)],chats=[],users=[],final=True)]
        self.cycle();detail=idx.detail('fixture',cid,5)
        self.assertTrue(detail['deleted']);self.assertEqual(detail['message']['text'],'频道消息')
        self.assertEqual(self.retention.status('fixture')['cursors'],{str(cid):{'pts':12}})

    def test_unknown_common_delete_does_not_match_channel_number(self):
        cfg=self.cfg(ids=[22,-1000000000077]);channel=types.Message(id=5,peer_id=types.PeerChannel(77),date=NOW,message='channel')
        events=ev.extract(self.entry,cfg,difference(12,[channel],[types.UpdateDeleteMessages(messages=[5],pts=12,pts_count=1)]))
        self.assertNotIn('delete',[e['kind'] for e in events]);self.assertIn('unattributed',[e['kind'] for e in events])

    def test_same_identity_scope_differences_are_not_shared_with_other_case(self):
        tm.create_case('case-two');tm.import_authkey('fixture',2,b'A'*256);iso.bind_identity(iso.lookup('fixture'),SimpleNamespace(id=100))
        other=iso.associate('fixture','case-two');entry=iso.lookup(other['account_id'])
        self.fake.all_dialogs.append(SimpleNamespace(id=33,name='另一会话',is_channel=False,input_entity=33))
        self.cfg();self.cfg(entry,ids=[33]);self.cycle()
        self.assertEqual(sum(isinstance(r,functions.updates.GetStateRequest) for r in self.fake.requests),1)
        self.fake.add(1);foreign=types.Message(id=30,peer_id=types.PeerUser(33),date=NOW,message='仅第二案件')
        self.fake.responses=[difference(11,[self.fake.messages[0],foreign])];self.cycle()
        self.assertEqual([m['dialog_id'] for m in idx.search('fixture')['items']],[22])
        self.assertEqual([m['dialog_id'] for m in idx.search(entry['account_id'])['items']],[33])
        self.assertEqual(sum(isinstance(r,functions.updates.GetDifferenceRequest) for r in self.fake.requests),1)

    def test_thread_pause_resume_and_restart_does_not_auto_capture(self):
        self.retention.start('fixture',{'dialog_ids':[22]})
        deadline=time.monotonic()+5
        while self.retention.status('fixture')['state']!='listening' and time.monotonic()<deadline:time.sleep(.02)
        self.assertEqual(self.retention.status('fixture')['state'],'listening')
        other=ev.RetentionManager()
        with self.assertRaises(ValueError):other.start('fixture',{'dialog_ids':[22]})
        self.retention.stop('fixture')
        for run in self.retention.runs.values():run['thread'].join(5)
        self.assertFalse(self.retention.busy());self.assertEqual(self.retention.status('fixture')['state'],'paused')
        self.assertEqual(other.status('fixture')['cursors']['common']['pts'],10);self.assertEqual(other.runs,{})
        self.retention.start('fixture',{'dialog_ids':[22]});self.retention.shutdown()
        self.assertTrue(all(not r['thread'].is_alive() for r in self.retention.runs.values()))


if __name__=='__main__':unittest.main()
