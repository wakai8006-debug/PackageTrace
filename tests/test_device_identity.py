import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'modules/mobile-forensics/engine'))
from device_sources import DeviceSources


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.adb=Mock()
        self.adb.require.return_value={'serial':'OWNED','model':'Listed model','state':'device'}
        self.sources=DeviceSources(SimpleNamespace(adb=self.adb))

    def test_reads_selected_authorized_identity_once_and_only_returns_allowed_fields(self):
        self.adb.run.return_value='[ro.product.model]: [M2012K11AC]\n[ro.product.manufacturer]: [Xiaomi]\n[ro.build.version.release]: [12]\n[private.token]: [never return this]\n'
        result=self.sources.identity('OWNED')
        self.assertEqual(result['model'],'M2012K11AC');self.assertEqual(result['systemLabel'],'Android 12')
        self.assertNotIn('never return',str(result));result['model']='edited'
        self.assertEqual(self.sources.identity('OWNED')['model'],'M2012K11AC')
        self.adb.run.assert_called_once_with('OWNED','shell','getprop',timeout=3)
        self.adb.require.assert_called_with('OWNED')

    def test_brand_does_not_claim_harmony_next_or_grant_new_capabilities(self):
        self.adb.run.return_value='[ro.product.brand]: [HUAWEI]\n[ro.build.version.release]: [12]\n'
        result=self.sources.identity('OWNED')
        self.assertEqual(result['platform'],'android-adb');self.assertIn('请在手机核对',result['systemLabel'])
        self.assertNotIn('capabilities',result)

    def test_unauthorized_device_is_not_queried_and_read_failure_is_nonblocking(self):
        self.adb.require.side_effect=ValueError('未授权')
        with self.assertRaises(ValueError):self.sources.identity('OWNED')
        self.adb.run.assert_not_called()
        self.adb.require.side_effect=None;self.adb.run.side_effect=ValueError('timeout')
        self.assertEqual(self.sources.identity('OWNED')['model'],'Listed model')

    def test_window_identity_stays_operator_supplied(self):
        with patch.object(self.sources,'require',return_value={'model':'Operator iPhone','platform':'ios','sourceType':'windows-mirror','provenance':{'osVersion':'manual'}}):
            result=self.sources.identity('window:owned')
        self.assertEqual(result['identitySource'],'operator');self.adb.run.assert_not_called()
