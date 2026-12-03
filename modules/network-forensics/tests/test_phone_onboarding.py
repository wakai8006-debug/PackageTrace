import asyncio
import hashlib
import json
import pathlib
import plistlib
import socket
import struct
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]/'engine'))
from mobile_certificate import certificate_material, mobile_certificate, adb_push_certificate, adb_read_certificate
from devices import exact
from adb_connection import AdbConnection


class PhoneCertificates(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = pathlib.Path(self.temp.name)
        self.meta, self.der, self.profile = certificate_material(self.root)

    def tearDown(self): self.temp.cleanup()

    def payload(self, action='install', platform='ios'):
        return {'device': 'FIXTURE-PHONE', 'platform': platform, 'action': action, 'confirmation': 'FIXTURE-PHONE'}

    def ios(self, profiles, paired=True):
        cm = AsyncMock(); cm.__aenter__.return_value = types.SimpleNamespace(paired=paired)
        svc = AsyncMock(); svc.__aenter__.return_value = svc
        svc.get_profile_list.side_effect = profiles
        return cm, svc

    def installed(self):
        return {'ProfileMetadata': {self.meta['profileIdentifier']: {'PayloadUUID': self.meta['profileUuid']}}}

    def test_public_payload_consistent_and_workspace_scoped(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        profile = plistlib.loads(self.profile)
        cert = x509.load_der_x509_certificate(profile['PayloadContent'][0]['PayloadContent'])
        self.assertEqual(cert.fingerprint(hashes.SHA256()).hex(), self.meta['sha256'])
        self.assertEqual(self.profile, certificate_material(self.root)[2])
        self.assertEqual(len(profile['PayloadContent']), 1)
        self.assertEqual(profile['PayloadContent'][0]['PayloadType'], 'com.apple.security.root')
        self.assertNotIn(b'PRIVATE KEY', self.profile)
        with tempfile.TemporaryDirectory() as other:
            self.assertNotEqual(certificate_material(other)[0]['profileIdentifier'], self.meta['profileIdentifier'])

    def test_ios_push_no_export_then_confirm_and_idempotent(self):
        cm, svc = self.ios([{'ProfileMetadata': {}}, self.installed()])
        with patch('mobile_certificate.lockdown', AsyncMock(return_value=cm)) as ld, patch('pymobiledevice3.services.mobile_config.MobileConfigService', return_value=svc):
            result = asyncio.run(mobile_certificate(self.payload(), self.root))
        self.assertTrue(result['installed']); self.assertFalse(result['trustVerified'])
        self.assertTrue(ld.call_args.kwargs['pair'])
        svc.install_profile.assert_awaited_once_with(self.profile)
        saved = json.loads((self.root/'device-operations'/result['id']/'operation.json').read_text('utf-8'))
        self.assertEqual(saved['sha256'], self.meta['sha256'])
        self.assertNotIn('private', json.dumps(saved).lower())
        cm, svc = self.ios([self.installed()])
        with patch('mobile_certificate.lockdown', AsyncMock(return_value=cm)), patch('pymobiledevice3.services.mobile_config.MobileConfigService', return_value=svc):
            result = asyncio.run(mobile_certificate(self.payload(), self.root))
        svc.install_profile.assert_not_awaited(); self.assertTrue(result['installed'])

    def test_unconfirmed_and_mismatched_profiles_never_report_success(self):
        cm, svc = self.ios([{}, {}])
        with patch('mobile_certificate.lockdown', AsyncMock(return_value=cm)), patch('pymobiledevice3.services.mobile_config.MobileConfigService', return_value=svc):
            result = asyncio.run(mobile_certificate(self.payload(), self.root))
        self.assertEqual(result['state'], 'awaiting_phone'); self.assertFalse(result['installed'])
        mismatch = self.installed(); mismatch['ProfileMetadata'][self.meta['profileIdentifier']]['PayloadUUID'] = 'another'
        cm, svc = self.ios([mismatch])
        with patch('mobile_certificate.lockdown', AsyncMock(return_value=cm)), patch('pymobiledevice3.services.mobile_config.MobileConfigService', return_value=svc):
            with self.assertRaisesRegex(ValueError, '未覆盖'): asyncio.run(mobile_certificate(self.payload(), self.root))
        svc.install_profile.assert_not_awaited()

    def test_readonly_never_pairs_and_failed_install_is_audited(self):
        cm, svc = self.ios([], paired=False)
        with patch('mobile_certificate.lockdown', AsyncMock(return_value=cm)) as ld:
            result = asyncio.run(mobile_certificate(self.payload('status'), self.root))
        self.assertEqual(result['state'], 'needs_authorization'); self.assertFalse(ld.call_args.kwargs['pair'])
        self.assertFalse((self.root/'device-operations').exists())
        cm, svc = self.ios([{}]); svc.install_profile.side_effect = RuntimeError('USB disconnected')
        with patch('mobile_certificate.lockdown', AsyncMock(return_value=cm)), patch('pymobiledevice3.services.mobile_config.MobileConfigService', return_value=svc):
            with self.assertRaisesRegex(RuntimeError, 'disconnected'): asyncio.run(mobile_certificate(self.payload(), self.root))
        audits = list((self.root/'device-operations').glob('*/operation.json'))
        self.assertEqual(len(audits), 1); self.assertEqual(json.loads(audits[0].read_text('utf-8'))['state'], 'failed')
        with self.assertRaises(ValueError): asyncio.run(mobile_certificate(dict(self.payload(), confirmation='other-phone'), self.root))

    def test_android_delivery_checks_bytes_and_only_opens_settings_on_modern_versions(self):
        observed = []
        def shell(device, command):
            observed.append((device, command))
            return b'34\n' if 'getprop' in command else b'Starting: Intent { act=android.settings.SECURITY_SETTINGS }'
        with patch('mobile_certificate.adb_devices', return_value=[{'id':'FIXTURE-PHONE','state':'device','name':'Android fixture'}]), patch('mobile_certificate.adb_push_certificate') as push, patch('mobile_certificate.adb_read_certificate', return_value=self.der), patch('mobile_certificate.adb_read', side_effect=shell):
            result = asyncio.run(mobile_certificate(self.payload(platform='android'), self.root))
        push.assert_called_once_with('FIXTURE-PHONE', self.meta['phonePath'], self.der)
        self.assertTrue(result['transferred']); self.assertTrue(result['settingsOpened'])
        self.assertIsNone(result['installed']); self.assertFalse(result['trustVerified'])
        self.assertEqual(observed[-1][1], 'shell:am start -a android.settings.SECURITY_SETTINGS')
        with patch('mobile_certificate.adb_devices', return_value=[{'id':'FIXTURE-PHONE','state':'device','name':'Android fixture'}]), patch('mobile_certificate.adb_push_certificate'), patch('mobile_certificate.adb_read_certificate', return_value=b'wrong'), patch('mobile_certificate.adb_read') as shell:
            with self.assertRaisesRegex(ValueError, '不一致'): asyncio.run(mobile_certificate(self.payload(platform='android'), self.root))
        shell.assert_not_called()

    def test_android_unauthorized_or_disconnected_does_not_write(self):
        with patch('mobile_certificate.adb_devices', return_value=[{'id':'FIXTURE-PHONE','state':'unauthorized'}]), patch('mobile_certificate.adb_push_certificate') as push:
            result = asyncio.run(mobile_certificate(self.payload(platform='android'), self.root))
        push.assert_not_called(); self.assertEqual(result['state'], 'needs_authorization')
        with patch('mobile_certificate.adb_devices', return_value=[{'id':'OTHER-PHONE','state':'device'}]), patch('mobile_certificate.adb_push_certificate') as push:
            with self.assertRaisesRegex(ValueError, '断开'): asyncio.run(mobile_certificate(self.payload(platform='android'), self.root))
        push.assert_not_called()

    def test_adb_sync_real_socket_transfer_and_readback(self):
        received = []; errors = []; threads = []
        def connect(device, service):
            self.assertEqual((device, service), ('FIXTURE-PHONE','sync:'))
            client, server = socket.socketpair()
            def serve():
                try:
                    with server:
                        kind, length = struct.unpack('<4sI', exact(server, 8)); name = exact(server, length)
                        if kind == b'SEND':
                            self.assertEqual(name, (self.meta['phonePath']+',33188').encode())
                            kind, length = struct.unpack('<4sI', exact(server, 8)); self.assertEqual(kind,b'DATA')
                            received.append(exact(server,length)); self.assertEqual(exact(server,8)[:4],b'DONE')
                            server.sendall(b'OKAY\0\0\0\0')
                        else:
                            self.assertEqual(kind,b'RECV');self.assertEqual(name,self.meta['phonePath'].encode())
                            server.sendall(b'DATA'+struct.pack('<I',len(received[0]))+received[0]+b'DONE\0\0\0\0')
                except BaseException as ex: errors.append(ex)
            t = threading.Thread(target=serve);t.start();threads.append(t)
            return client
        with patch('mobile_certificate.adb_socket', side_effect=connect):
            adb_push_certificate('FIXTURE-PHONE', self.meta['phonePath'], self.der)
            result = adb_read_certificate('FIXTURE-PHONE', self.meta['phonePath'])
        for t in threads: t.join(3)
        self.assertFalse(errors, errors); self.assertEqual(hashlib.sha256(result).hexdigest(), self.meta['sha256'])


class ConnectionReuse(unittest.TestCase):
    def test_explicit_device_selects_its_server_not_another_phone(self):
        manager = AdbConnection()
        with patch('adb_connection.candidate_ports', return_value=[5037,51000]), patch('adb_connection.server_devices', side_effect=['OTHER device','FIXTURE device']), patch.object(manager.owned,'ensure') as start:
            self.assertEqual(manager.ensure('FIXTURE'),51000)
        start.assert_not_called()
        with patch('adb_connection.candidate_ports', return_value=[5037]), patch('adb_connection.server_devices', return_value='OTHER device'):
            with self.assertRaisesRegex(ValueError,'未找到所选手机'):manager.ensure('FIXTURE')

    def test_reuses_non_default_adb_and_never_starts_or_stops_external_server(self):
        manager = AdbConnection()
        with patch('adb_connection.candidate_ports', return_value=[5037,51000]), patch('adb_connection.server_devices', side_effect=['','FIXTURE device']), patch.object(manager.owned,'ensure') as start, patch.object(manager.owned,'close') as close:
            self.assertEqual(manager.ensure(),51000); manager.close()
        start.assert_not_called();close.assert_called_once();self.assertIsNone(manager.owned.process)

    def test_starts_owned_only_when_no_responsive_server(self):
        manager = AdbConnection()
        with patch('adb_connection.candidate_ports', return_value=[5037]), patch('adb_connection.server_devices', side_effect=ConnectionRefusedError), patch.object(manager.owned,'ensure',return_value=52000) as start:
            self.assertEqual(manager.ensure(),52000); self.assertEqual(manager.ensure(),52000)
        start.assert_called_once()
