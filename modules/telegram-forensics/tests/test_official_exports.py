import hashlib
import importlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch


class OfficialExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.env = patch.dict(os.environ, {'PACKAGETRACE_TG_DATA': str(self.root),
            'PACKAGETRACE_TG_EVIDENCE_SIGNING_KEY': str(self.root / 'keys/private.pem'),
            'PACKAGETRACE_TG_EVIDENCE_PUBLIC_KEY': str(self.root / 'keys/public.pem')})
        self.env.start()
        self.tm = importlib.import_module('apkfx.telegram_mgr')
        self.original = {key: getattr(self.tm, key) for key in ('WORK', 'ACCOUNTS_DIR', '_REGISTRY_PATH', '_CASES_PATH', '_JOB_DIR')}
        self.tm.WORK = str(self.root)
        self.tm.ACCOUNTS_DIR = str(self.root / 'tg_accounts')
        self.tm._REGISTRY_PATH = str(self.root / 'tg_accounts/registry.json')
        self.tm._CASES_PATH = str(self.root / 'tg_accounts/cases.json')
        self.tm._JOB_DIR = str(self.root / 'tg_accounts/state/jobs')
        self.tm.create_case('CASE-A', title='合成测试案件')
        self.exports = importlib.import_module('apkfx.official_exports')
        self.manager = self.exports.Imports(self.root)

    def tearDown(self):
        self.manager.shutdown()
        for key, value in self.original.items():
            setattr(self.tm, key, value)
        self.env.stop()
        self.temp.cleanup()

    def json_export(self, folder='export-json', full=True):
        source = self.root / folder
        source.mkdir()
        (source / 'photos').mkdir()
        (source / 'photos/sample.png').write_bytes(b'only synthetic attachment bytes')
        chat = {'id': 22, 'name': '合成客服聊天', 'type': 'personal_chat', 'messages': [
            {'id': 1, 'type': 'message', 'date': '2026-10-18T09:00:00', 'date_unixtime': '1792285200',
             'from': '合成客服', 'from_id': 'user22', 'text': ['请联系 ', {'type': 'phone', 'text': '13800138000'}, ' 转账给收款人'],
             'photo': 'photos/sample.png'},
            {'id': 2, 'type': 'message', 'date': '2026-10-18T09:01:00', 'from': '测试者', 'from_id': 'user7',
             'reply_to_message_id': 1, 'text': '核对记录 <script>synthetic</script>'},
        ]}
        payload = {'personal_information': {'user_id': 7, 'first_name': '合成', 'last_name': '测试者', 'phone_number': '10000'},
                   'contacts': {'list': [{'first_name': '联系', 'last_name': '人', 'phone_number': '13800138000'}]},
                   'chats': {'list': [chat]}} if full else chat
        (source / 'result.json').write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8-sig')
        return source

    def html_export(self, folder='export-html'):
        source = self.root / folder
        chat = source / 'chats/chat_001'
        chat.mkdir(parents=True)
        (chat / 'photos').mkdir()
        (chat / 'photos/sample.jpg').write_bytes(b'synthetic jpeg')
        def page(content):
            return '<html><body><div class="page_header"><div class="text bold">合成 HTML 客服</div></div><div class="history">' + content + '</div></body></html>'
        (chat / 'messages.html').write_text(page('''<div class="message default clearfix" id="message11"><div class="body">
<div class="pull_right date details" title="18.10.2026 09:00:00 UTC+08:00">09:00</div>
<div class="from_name">合成客服</div><div class="text">收款信息<br>13800138000 <a href="https://example.invalid/pay">查看</a><script>NEVER_EXECUTE</script></div>
<div class="media_wrap"><a class="photo_wrap" href="photos/sample.jpg"><img src="photos/sample.jpg"></a></div></div></div>'''), encoding='utf-8')
        (chat / 'messages2.html').write_text(page('''<div class="message default clearfix joined" id="message12"><div class="body">
<div class="pull_right date details" title="18.10.2026 09:01:00 UTC+08:00">09:01</div><div class="reply_to details"><a href="messages.html#go_to_message11">this message</a></div>
<div class="text">后续聊天内容</div></div></div>'''), encoding='utf-8')
        return source

    def wait(self, job):
        for _ in range(300):
            row = self.manager.status(job)
            if row['state'] not in ('queued', 'importing'):
                return row
            time.sleep(.025)
        self.fail('import timed out')

    def import_source(self, source, copy_media=False, case_id='CASE-A', format='auto'):
        preview = self.manager.preview({'directory': str(source), 'format': format})
        result = self.manager.start({'preview_id': preview['preview_id'], 'case_id': case_id,
                                     'label': '合成离线资料', 'copy_media': copy_media})
        row = result if result.get('duplicate') else self.wait(result['job_id'])
        self.assertEqual(row['state'], 'done', row)
        return row

    def test_json_import_uses_existing_search_sensitive_matches_index_and_preserves_sources(self):
        source = self.json_export()
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.rglob('*') if p.is_file()}
        row = self.import_source(source)
        aid = row['account_id']
        data = self.tm.acquisition_data(aid)
        self.assertTrue(data['account']['offline_only'])
        self.assertFalse(data['account']['verified'])
        self.assertEqual(data['account']['credential_storage'], 'not_applicable_offline')
        self.assertEqual(data['stats']['messages'], 2)
        messages = data['dialogs'][0]['messages']
        self.assertEqual(messages[0]['sender_name'], '合成客服')
        self.assertTrue(messages[1]['out'])
        self.assertEqual(messages[1]['reply_to_msg_id'], 1)
        self.assertEqual(self.tm.acquisition_search(aid, '13800138000')['total'], 1)
        findings = self.tm.sensitive_findings_for_account(aid, kind='mobile')
        self.assertGreaterEqual(findings['total'], 1)
        self.tm.save_victim_anchors('CASE-A', {'text': 'V001|mobile|13800138000|合成测试'})
        self.assertGreaterEqual(self.tm.victim_matches_for_account(aid)['total'], 1)
        from apkfx import message_index, tg_quality
        self.assertTrue(message_index.status(aid)['available'])
        self.assertEqual(len(message_index.search(aid, q='收款人')['items']), 1)
        self.assertTrue(tg_quality.verify(aid, row['acquisition_id'])['valid'])
        self.assertTrue(all(hashlib.sha256(p.read_bytes()).hexdigest() == h for p, h in before.items()))
        raw = Path(self.tm._account_paths(self.tm._account_entry(aid))['acquisitions']) / row['acquisition_id'] / 'raw/export/result.json'
        self.assertEqual(raw.read_bytes(), (source / 'result.json').read_bytes())
        with self.assertRaisesRegex(ValueError, '离线资料'):
            self.tm._telethon_client(self.tm._account_entry(aid))

    def test_html_pagination_joined_authors_newlines_links_reply_and_unknown_direction(self):
        row = self.import_source(self.html_export())
        data = self.tm.acquisition_data(row['account_id'])
        self.assertEqual(data['stats']['messages'], 2)
        messages = data['dialogs'][0]['messages']
        self.assertEqual(messages[0]['sender_name'], messages[1]['sender_name'])
        self.assertEqual(messages[0]['sender_id'], 0)
        self.assertTrue(messages[0]['direction_unknown'])
        self.assertIn('收款信息\n13800138000', messages[0]['text'])
        self.assertNotIn('NEVER_EXECUTE', messages[0]['text'])
        self.assertIn('+08:00', messages[0]['date'])
        self.assertEqual(messages[1]['reply_to_msg_id'], 11)
        self.assertEqual(self.tm.acquisition_search(row['account_id'], 'example.invalid')['total'], 1)
        self.assertEqual(messages[1]['official_source']['file'], 'chats/chat_001/messages2.html')

    def test_referenced_attachment_is_scoped_to_account_and_detects_changes(self):
        source = self.json_export()
        row = self.import_source(source)
        media = self.tm.acquisition_data(row['account_id'])['dialogs'][0]['messages'][0]['media_file']
        self.assertEqual(self.exports.resolve_media(media, row['account_id']), str(source / 'photos/sample.png'))
        other = self.import_source(self.json_export('another-source', full=False))
        with self.assertRaises(ValueError):
            self.exports.resolve_media(media, other['account_id'])
        (source / 'photos/sample.png').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, '已变化'):
            self.exports.resolve_media(media, row['account_id'])

    def test_copy_mode_remains_readable_after_original_media_disappears(self):
        source = self.json_export()
        row = self.import_source(source, copy_media=True)
        message = self.tm.acquisition_data(row['account_id'])['dialogs'][0]['messages'][0]
        self.assertFalse(message['media_file'].startswith('official:'))
        (source / 'photos/sample.png').unlink()
        file = Path(self.tm.resolve_archive_media_path(message['media_file']))
        self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), message['media_sha256'])

    def test_duplicate_import_is_reused_only_within_same_case(self):
        source = self.json_export()
        row = self.import_source(source)
        same = self.import_source(source)
        self.assertTrue(same['duplicate'])
        self.assertEqual(row['account_id'], same['account_id'])
        self.tm.create_case('CASE-B', title='另一个合成案件')
        other = self.import_source(source, case_id='CASE-B')
        self.assertNotEqual(row['account_id'], other['account_id'])

    def test_changed_document_after_preview_fails_instead_of_silently_importing(self):
        source = self.json_export()
        preview = self.manager.preview({'directory': str(source)})
        (source / 'result.json').write_text('{}', encoding='utf-8')
        job = self.manager.start({'preview_id': preview['preview_id'], 'case_id': 'CASE-A', 'label': '更改测试'})
        result = self.wait(job['job_id'])
        self.assertEqual(result['state'], 'error')
        self.assertIn('发生变化', result['message'])

    def test_invalid_and_empty_folders_and_media_path_escape(self):
        with self.assertRaisesRegex(ValueError, '未找到官方导出'):
            self.exports.inspect_directory(self.root)
        source = self.json_export()
        (source / 'result.json').write_text('{broken', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '无法解析'):
            self.exports.inspect_directory(source)
        for relative in ('../outside.txt', '/etc/passwd', 'https://example.invalid/a', 'C:\\private\\x', 'file.txt:secret', '%2e%2e/outside'):
            with self.assertRaises(ValueError, msg=relative):
                self.exports._local(source, relative)

    def test_auto_prefers_json_and_single_chat_has_no_fabricated_self_identity(self):
        source = self.json_export(full=False)
        (source / 'messages.html').write_text('<div class="history"></div>', encoding='utf-8')
        preview = self.manager.preview({'directory': str(source)})
        self.assertEqual(preview['format'], 'json')
        self.assertTrue(preview['warnings'])
        row = self.import_source(source)
        data = self.tm.acquisition_data(row['account_id'])
        self.assertEqual(data['me'], {})
        self.assertEqual(data['stats']['messages'], 2)
        self.assertTrue(all(m['direction_unknown'] for m in data['dialogs'][0]['messages']))


if __name__ == '__main__':
    unittest.main()
