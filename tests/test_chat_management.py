"""Session management uses synthetic files inside a temporary workspace only."""
from pathlib import Path
from types import SimpleNamespace
import hashlib
import json
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'modules/mobile-forensics/engine'))
from chat_sessions import ChatSessions, ACTIVE


class ChatManagementTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='package-trace-management-')
        self.engine=SimpleNamespace(root=Path(self.tmp.name),lock=threading.RLock())
        self.chat=ChatSessions(self.engine)
        self.key='a'*32;self.other='b'*32
        for key in [self.key,self.other]:
            folder=self.chat.path(key);(folder/'originals').mkdir(parents=True)
            (folder/'originals/page.png').write_bytes(b'synthetic page '+key.encode())
            (folder/'originals/recording.mp4').write_bytes(b'synthetic video '+key.encode())
            row=dict(id=key,title='未命名聊天',caseName='case',appName='app',peer='peer',state='ended',
                     createdAt='2026-10-01T00:00:00Z',updatedAt='2026-10-01T00:00:00Z',pages=[],segments=[],marks=[],events=[])
            (folder/'session.json').write_text(json.dumps(row),encoding='utf8');self.chat.seal(key)
        (self.engine.root/'exports').mkdir();(self.engine.root/'exports/previous-copy.zip').write_bytes(b'exported copy')

    def tearDown(self):self.tmp.cleanup()

    def files(self,key):
        return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.chat.path(key)/'originals').iterdir()}

    def test_rename_preserves_media_directory_and_other_fields_with_audit(self):
        before=self.files(self.key);folder=self.chat.path(self.key)
        result=self.chat.command(self.key,{'action':'metadata','title':'客服聊天 · 已核对'})
        self.assertEqual(result['title'],'客服聊天 · 已核对')
        self.assertEqual([result[k] for k in ['caseName','appName','peer']],['case','app','peer'])
        self.assertEqual(before,self.files(self.key));self.assertTrue(folder.is_dir())
        self.assertIn('未命名聊天',result['events'][-1]['message'])
        self.assertEqual(json.loads((folder/'manifest.json').read_text(encoding='utf8'))['session']['title'],result['title'])
        with self.assertRaises(ValueError):self.chat.command(self.key,{'action':'metadata','title':'   '})
        self.assertEqual(self.chat.get(self.other)['title'],'未命名聊天')

    def test_delete_only_confirmed_session_preserves_other_session_and_exports(self):
        before=self.files(self.other)
        with self.assertRaises(ValueError):self.chat.delete(self.key,'wrong')
        self.assertTrue(self.chat.path(self.key).exists())
        self.assertEqual(self.chat.delete(self.key,self.key),{'deleted':True,'id':self.key})
        self.assertFalse(self.chat.path(self.key).exists());self.assertEqual(before,self.files(self.other))
        self.assertEqual([r['id'] for r in self.chat.listing()],[self.other])
        self.assertEqual((self.engine.root/'exports/previous-copy.zip').read_bytes(),b'exported copy')

    def test_active_and_finalizing_thread_cannot_be_deleted(self):
        for state in ACTIVE:
            self.chat.update(self.key,state=state)
            with self.assertRaises(ValueError):self.chat.delete(self.key,self.key)
        self.chat.update(self.key,state='ended')
        self.chat.runs[self.key]={'thread':SimpleNamespace(is_alive=lambda:True)}
        with self.assertRaises(ValueError):self.chat.delete(self.key,self.key)
        self.assertTrue(self.chat.path(self.key).exists())

    def test_path_escape_missing_session_and_links_rejected(self):
        with self.assertRaises(ValueError):self.chat.delete('../other','../other')
        with self.assertRaises(FileNotFoundError):self.chat.delete('c'*32,'c'*32)
        with patch.object(self.chat,'path',return_value=self.engine.root):
            with self.assertRaises(ValueError):self.chat.delete(self.key,self.key)
        original=Path.is_junction
        with patch.object(Path,'is_junction',lambda p: p.name=='originals' or original(p)):
            with self.assertRaises(ValueError):self.chat.delete(self.key,self.key)
        self.assertTrue(self.chat.path(self.key).exists());self.assertTrue(self.files(self.key))

    def test_locked_file_keeps_record_retryable(self):
        with patch('chat_sessions.shutil.rmtree',side_effect=PermissionError('fixture lock')):
            with self.assertRaisesRegex(ValueError,'关闭占用'):self.chat.delete(self.key,self.key)
        self.assertEqual(self.chat.get(self.key)['id'],self.key)
        self.assertEqual(len(self.chat.listing()),2)
        self.chat.delete(self.key,self.key);self.assertFalse(self.chat.path(self.key).exists())


if __name__=='__main__':unittest.main()
