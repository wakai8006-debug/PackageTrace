import os
from pathlib import Path
import tempfile
import unittest
import json

class DesktopPathTests(unittest.TestCase):
    def test_custom_case_evidence_reference_and_private_denial(self):
        from apkfx import telegram_mgr as tm
        with tempfile.TemporaryDirectory() as data, tempfile.TemporaryDirectory() as custom:
            old=(tm.ACCOUNTS_DIR,tm._CASES_PATH)
            try:
                tm.ACCOUNTS_DIR=data;tm._CASES_PATH=str(Path(data)/'cases.json')
                Path(tm._CASES_PATH).write_text(json.dumps({'example':{'root':custom}}))
                media=Path(custom)/'accounts/acct/acquisitions/acq/media/test.png';media.parent.mkdir(parents=True);media.write_bytes(b'fixture')
                private=Path(custom)/'accounts/acct/private/account.session';private.parent.mkdir();private.write_bytes(b'do-not-serve')
                reference=tm._archive_relative(str(media))
                self.assertTrue(reference.startswith('case:example/'))
                self.assertEqual(tm.resolve_archive_media_path(reference),str(media.resolve()))
                self.assertEqual(tm.resolve_archive_media_path('case:example/accounts/acct/acquisitions/acq/media/../../../private/account.session'),'')
                self.assertEqual(tm.resolve_archive_media_path(tm._archive_relative(str(private))),'')
                self.assertEqual(tm._resolve_archive_reference('case:example/../../escape'),'')
                self.assertEqual(tm._resolve_archive_reference('case:unknown/file'),'')
            finally:tm.ACCOUNTS_DIR,tm._CASES_PATH=old
    def test_windows_reserved_names(self):
        from apkfx.telegram_mgr import _safe_component
        for source in ['CON','nul.txt','LPT1','COM9']:
            self.assertTrue(_safe_component(source).startswith('_'))
        self.assertEqual(_safe_component('..'),'default')
    def test_dpapi_round_trip(self):
        import local_secrets
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'connection.dpapi';local_secrets.write(path,{'apiHash':'synthetic-fixture'})
            self.assertNotIn(b'synthetic-fixture',path.read_bytes());self.assertEqual(local_secrets.read(path),{'apiHash':'synthetic-fixture'})

if __name__=='__main__':unittest.main()
