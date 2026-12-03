"""Reproducible 100k-message offline index benchmark with synthetic signed files."""
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'modules/telegram-forensics/engine'),str(ROOT/'modules/telegram-forensics/tests'),str(ROOT/'sdk/python_runtime')]
import test_tg_workspace as fixture
from apkfx import telegram_mgr as tm,message_index as idx,account_isolation as iso,evidence_signing

case=fixture.WorkspaceTests();case.setUp()
try:
    entry=case.entry;path=iso.root_for(entry)/'acquisitions/synthetic-100k';path.mkdir(parents=True)
    payload={'account':{'account_id':entry['account_id'],'case_id':entry['case_id']},'acquisition_id':'synthetic-100k',
             'finished_at':'2026-10-05T00:00:00Z','seal_sequence':1,'dialogs':[{'id':22,'name':'十万条合成聊天','messages':[
                 {'id':n,'date':'2026-10-04T12:00:00Z','text':f'合成聊天记录 {n} '+('独特收款线索' if n==98765 else '普通消息内容'),'reply_to_msg_id':n-1 if n>1 else None}
                 for n in range(1,100001)]}]}
    tm._write_json_atomic(str(path/'result.json'),payload);original=tm._sha256_file(str(path/'result.json'))
    tm._write_json_atomic(str(path/'manifest.json'),{'files':{'result.json':original},'account':payload['account'],'acquisition_id':'synthetic-100k'})
    tm._write_json_atomic(str(path/'signature.json'),evidence_signing.sign_file(str(path/'manifest.json')))
    del payload
    built=idx.rebuild('fixture');assert built['messages']==100000
    def timed(fn):
        start=time.perf_counter();result=fn();return result,round((time.perf_counter()-start)*1000,2)
    first,first_ms=timed(lambda:idx.search('fixture'));assert len(first['items'])==60
    second,second_ms=timed(lambda:idx.search('fixture',cursor=first['cursor']));assert second['items'][0]['message_id']==99940
    found,search_ms=timed(lambda:idx.search('fixture',q='独特收款线索'));assert [m['message_id'] for m in found['items']]==[98765]
    broad,broad_ms=timed(lambda:idx.search('fixture',q='普通消息内容'));assert len(broad['items'])==60
    detail,detail_ms=timed(lambda:idx.detail('fixture',22,98765));assert detail['message']['reply_to_msg_id']==98764
    assert tm._sha256_file(str(path/'result.json'))==original
    report={**built,'first_page_ms':first_ms,'next_page_ms':second_ms,'rare_phrase_ms':search_ms,'common_phrase_ms':broad_ms,'detail_ms':detail_ms,
            'index_bytes':idx.path_for(entry).stat().st_size,'original_bytes':(path/'result.json').stat().st_size,'source_unchanged':True,'synthetic':True}
    (ROOT/'.test-data/tg-016-index-benchmark.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
finally:case.tearDown()
