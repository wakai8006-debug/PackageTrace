"""Public source defaults and transient Windows file sharing failures."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apkfx import account_isolation as isolation, telegram_mgr as tm


class PublicConfigTests(unittest.TestCase):
    def test_source_has_no_shared_online_credentials(self):
        with patch.dict(os.environ, {'TG_API_ID': '', 'TG_API_HASH': ''}, clear=False):
            os.environ.pop('TG_API_ID')
            os.environ.pop('TG_API_HASH')
            self.assertEqual(tm._creds(), (0, ''))

    def test_missing_credentials_stop_before_network_client_creation(self):
        with patch.object(isolation, 'require_link'), \
             patch.object(isolation, 'credential_config', return_value={'api_id': 0, 'api_hash': ''}), \
             patch.object(isolation, 'client_class') as client:
            with self.assertRaisesRegex(ValueError, 'API ID'):
                tm._telethon_client({'account_id': 'synthetic-public-config'})
            client.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'Windows file sharing retry')
    def test_atomic_json_retries_temporary_sharing_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'job.json'
            path.write_text('{"old":true}', encoding='utf-8')
            replace = os.replace
            calls = []

            def busy_then_replace(src, dst):
                calls.append(1)
                self.assertEqual(json.loads(path.read_text('utf-8')), {'old': True})
                if len(calls) < 3:
                    raise PermissionError('synthetic sharing violation')
                return replace(src, dst)

            with patch.object(tm.os, 'replace', side_effect=busy_then_replace), patch.object(tm.time, 'sleep'):
                tm._write_json_atomic(str(path), {'new': True})
            self.assertEqual(json.loads(path.read_text('utf-8')), {'new': True})
            self.assertEqual(len(calls), 3)
            self.assertFalse(list(Path(folder).glob('*.tmp')))

    def test_atomic_json_failure_keeps_old_file_and_cleans_temporary_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'job.json'
            path.write_text('{"old":true}', encoding='utf-8')
            with patch.object(tm.os, 'replace', side_effect=PermissionError('synthetic permanent denial')), \
                 patch.object(tm.time, 'sleep'):
                with self.assertRaises(PermissionError):
                    tm._write_json_atomic(str(path), {'new': True})
            self.assertEqual(json.loads(path.read_text('utf-8')), {'old': True})
            self.assertFalse(list(Path(folder).glob('*.tmp')))
