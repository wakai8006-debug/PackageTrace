import asyncio
import hashlib
import pathlib
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'engine'))
from capture_preparation import cache_profile, cached_upload, prepare_capture, profile_document


class CapturePreparation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = pathlib.Path(self.temp.name)
        (self.root / 'uploads').mkdir()
        self.upload = 'a' * 32
        self.data = plistlib.dumps({'PayloadType': 'Configuration', 'PayloadIdentifier': 'test.cfnetwork',
            'PayloadDisplayName': 'CFNetwork Diagnostics', 'PayloadContent': [{'PayloadType': 'com.apple.defaults.managed'}]})
        (self.root / 'uploads' / self.upload).write_bytes(self.data)
        self.payload = {'device': 'PHONE-A', 'confirmation': 'PHONE-A', 'kind': 'diagnostics'}

    def tearDown(self): self.temp.cleanup()

    def blocked(self, action):
        return {'ready': False, 'next': action, 'checks': [{'id': action, 'action': action, 'state': 'blocked', 'message': action}]}

    def test_profile_cache_intact_and_no_html_or_unrelated_payload(self):
        meta = cache_profile(self.root, self.upload)
        self.assertFalse(meta['signatureVerified'])
        upload, loaded = cached_upload(self.root)
        self.assertEqual((self.root / 'uploads' / upload).read_bytes(), self.data)
        self.assertEqual(meta['sha256'], hashlib.sha256(self.data).hexdigest())
        for bad in (b'<html>login</html>', plistlib.dumps({'PayloadType': 'Configuration', 'PayloadIdentifier': 'vpn'})):
            with self.assertRaises(ValueError): profile_document(bad)
        doc = plistlib.loads(self.data); doc['PayloadContent'][0]['PayloadType'] = 'com.apple.security.root'
        with self.assertRaises(ValueError): profile_document(plistlib.dumps(doc))
        (self.root / 'profiles' / (meta['sha256'] + '.mobileconfig')).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, '校验失败'): cached_upload(self.root)

    def test_signed_cms_profile_content_is_inspected_without_claiming_signature_verification(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives.serialization import pkcs7
        from datetime import datetime, timedelta, timezone
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'Test signer')])
        cert = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(datetime.now(timezone.utc)).not_valid_after(datetime.now(timezone.utc) + timedelta(days=1)).sign(key, hashes.SHA256())
        data = pkcs7.PKCS7SignatureBuilder().set_data(self.data).add_signer(cert, key, hashes.SHA256()).sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary])
        self.assertEqual(profile_document(data)['PayloadDisplayName'], 'CFNetwork Diagnostics')

    def test_prepare_sequences_pair_install_mount_then_ready_and_cleans_staged_file(self):
        cache_profile(self.root, self.upload)
        checks = [self.blocked('pair'), self.blocked('profile'), self.blocked('mount'), self.blocked('mount'), {'ready': True, 'next': None, 'checks': []}]
        writes = []
        async def operate(p, root):
            self.assertEqual(p['device'], 'PHONE-A'); self.assertEqual(p['confirmation'], 'PHONE-A')
            if p['operation'] == 'profile-install': self.assertEqual((root / 'uploads' / p['upload']).read_bytes(), self.data)
            writes.append(p); return {'id': str(len(writes)), 'state': 'completed'}
        with patch('capture_preparation.inspect_setup', AsyncMock(side_effect=checks)), patch('capture_preparation.device_operation', side_effect=operate):
            report = asyncio.run(prepare_capture(self.payload, self.root))
        self.assertTrue(report['ready']); self.assertEqual([p['operation'] for p in writes], ['pair', 'profile-install', 'mount'])
        self.assertFalse((self.root / 'uploads' / writes[1]['upload']).exists())

    def test_existing_profile_ready_no_reinstall_and_pending_phone_not_repeated(self):
        cache_profile(self.root, self.upload)
        with patch('capture_preparation.inspect_setup', AsyncMock(return_value={'ready': True, 'checks': []})), patch('capture_preparation.device_operation', AsyncMock()) as op:
            self.assertTrue(asyncio.run(prepare_capture(self.payload, self.root))['ready']); op.assert_not_awaited()
        with patch('capture_preparation.inspect_setup', AsyncMock(side_effect=[self.blocked('profile'), self.blocked('profile')])), patch('capture_preparation.device_operation', AsyncMock(return_value={'id': 'fixture'})) as op:
            self.assertFalse(asyncio.run(prepare_capture(self.payload, self.root))['ready']); op.assert_awaited_once()

    def test_missing_profile_and_bad_device_never_install(self):
        with patch('capture_preparation.inspect_setup', AsyncMock(return_value=self.blocked('profile'))), patch('capture_preparation.device_operation', AsyncMock()) as op:
            self.assertFalse(asyncio.run(prepare_capture(self.payload, self.root))['ready']); op.assert_not_awaited()
            with self.assertRaises(ValueError): asyncio.run(prepare_capture(dict(self.payload, confirmation='PHONE-B'), self.root))


if __name__ == '__main__': unittest.main()
