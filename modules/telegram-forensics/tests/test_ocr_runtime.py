"""Exercise the actual bundled engine offline, including damaged portable bundles."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw, ImageFont
import ocr_runtime


class BundledOcrTests(unittest.TestCase):
    def test_offline_chinese_english_and_unicode_path_without_system_tools(self):
        with tempfile.TemporaryDirectory(prefix='包迹 OCR ') as folder:
            file=Path(folder)/'截图 sample.png'
            image=Image.new('RGB',(1100,230),'white')
            draw=ImageDraw.Draw(image)
            font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',44)
            draw.text((30,20),'聊天记录 测试证据',font=font,fill='black')
            draw.text((30,85),'聊天記錄 測試證據',font=font,fill='black')
            draw.text((30,150),'Invoice TEST 20261001',font=font,fill='black')
            image.save(file);original=file.read_bytes()
            with patch.dict(os.environ,{'PATH':'','TESSDATA_PREFIX':'C:/missing-models'}):
                ocr_runtime._cache.clear()
                state=ocr_runtime.status()
                self.assertTrue(state['available'],state)
                self.assertEqual(state['source'],'bundled')
                self.assertEqual(state['languages'],['chi_sim','chi_tra','eng'])
                result=ocr_runtime.recognize(file)
            self.assertIn('聊天',result)
            self.assertIn('Invoice',result)
            self.assertIn('20261001',result)
            self.assertEqual(original,file.read_bytes())

    def test_missing_or_corrupt_model_is_reported_instead_of_system_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'tessdata').mkdir()
            files={}
            for name in ['tesseract.exe']+[f'tessdata/{lang}.traineddata' for lang in ocr_runtime.REQUIRED_LANGS]:
                (root/name).write_bytes(b'fixture')
                files[name]=hashlib.sha256(b'fixture').hexdigest()
            (root/'SOURCES.json').write_text(json.dumps({'files':files}),encoding='utf-8')
            with patch.object(ocr_runtime,'tool_root',return_value=root),patch.object(ocr_runtime,'_run') as run:
                (root/'tessdata/chi_sim.traineddata').unlink()
                self.assertFalse(ocr_runtime.status()['available'])
                (root/'tessdata/chi_sim.traineddata').write_bytes(b'corrupt')
                self.assertIn('校验失败',ocr_runtime.status()['error'])
                run.assert_not_called()

    def test_unsupported_language_and_missing_image_have_actionable_errors(self):
        with self.assertRaisesRegex(ValueError,'支持简体中文'):
            ocr_runtime.require('../../external')
        with self.assertRaisesRegex(ValueError,'图片不存在'):
            ocr_runtime.recognize(Path(tempfile.gettempdir())/'missing-ocr-fixture.png')
