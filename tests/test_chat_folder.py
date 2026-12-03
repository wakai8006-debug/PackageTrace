"""Folder opening must stay scoped to a recorded session, with no evidence mutations."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'modules/mobile-forensics/engine'), str(ROOT/'sdk/python_runtime')]
from fastapi import HTTPException
from chat_sessions import ChatSessions
from main import open_chat_folder


class ChatFolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='包迹-folder-')
        self.chat = object.__new__(ChatSessions)
        self.chat.root = Path(self.tmp.name)/'chat-sessions'
        self.chat.root.mkdir()
        self.chat.lock = threading.RLock()
        self.key = 'a'*32
        self.folder = self.chat.path(self.key)
        self.folder.mkdir()
        (self.folder/'originals').mkdir()
        (self.folder/'session.json').write_text(json.dumps({'id':self.key}), encoding='utf-8')
        (self.folder/'originals/page.png').write_bytes(b'fixture')
        self.opener = patch('main.os.startfile'); self.open = self.opener.start()

    def tearDown(self):
        self.opener.stop();self.tmp.cleanup()

    def test_opens_selected_session_without_changing_evidence(self):
        before = {p.relative_to(self.folder):p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}
        result = open_chat_folder(self.chat,self.key)
        self.assertEqual(result,{'opened':True,'path':str(self.folder.resolve())})
        self.open.assert_called_once_with(str(self.folder.resolve()),'open')
        self.assertEqual(before,{p.relative_to(self.folder):p.read_bytes() for p in self.folder.rglob('*') if p.is_file()})

    def test_selection_uses_its_own_folder(self):
        key='b'*32;folder=self.chat.path(key);folder.mkdir();(folder/'session.json').write_text(json.dumps({'id':key}))
        open_chat_folder(self.chat,key)
        self.open.assert_called_once_with(str(folder.resolve()),'open')

    def test_missing_or_unrecorded_folder_does_not_open_or_recreate(self):
        for key in ['c'*32,'d'*32]:
            if key.startswith('d'):self.chat.path(key).mkdir()
            with self.assertRaises(HTTPException) as error:open_chat_folder(self.chat,key)
            self.assertEqual(error.exception.status_code,404)
        self.assertFalse(self.chat.path('c'*32).exists());self.open.assert_not_called()

    def test_path_traversal_and_redirected_folder_rejected(self):
        for key in ['..','../../Windows','C:\\Windows',self.key+'/originals']:
            with self.assertRaises(ValueError):open_chat_folder(self.chat,key)
        with patch.object(self.chat,'path',return_value=Path(self.tmp.name)):
            with self.assertRaises(HTTPException) as error:open_chat_folder(self.chat,self.key)
            self.assertEqual(error.exception.status_code,403)
        self.open.assert_not_called()

    def test_explorer_failure_keeps_path_for_manual_open(self):
        self.open.side_effect=OSError('fixture failure')
        with self.assertRaises(HTTPException) as error:open_chat_folder(self.chat,self.key)
        self.assertEqual(error.exception.status_code,500)
        self.assertIn(str(self.folder.resolve()),error.exception.detail)


if __name__=='__main__':unittest.main()
