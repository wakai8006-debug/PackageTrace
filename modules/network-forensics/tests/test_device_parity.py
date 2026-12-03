import contextlib,hashlib,json,pathlib,sys,tempfile,types,unittest
from unittest.mock import AsyncMock,patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'engine'))
from devices import device_operation

def manager():
    svc=AsyncMock();svc.__aenter__.return_value=svc;return svc

class Devices(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.temp.name);self.ld=manager()
        self.mock=patch('devices.lockdown',AsyncMock(return_value=self.ld));self.mock.start()
    def tearDown(self):self.mock.stop();self.temp.cleanup()
    def payload(self,op,**extra):return {'device':'TEST-PHONE','confirmation':'TEST-PHONE','operation':op,**extra}
    async def test_wireless_readback_not_write_claim(self):
        self.ld.get_enable_wifi_connections.return_value=True
        r=await device_operation(self.payload('wireless-status'),self.root);self.assertTrue(r['result']['enabled']);self.ld.set_enable_wifi_connections.assert_not_awaited()
        r=await device_operation(self.payload('wireless-on'),self.root);self.ld.set_enable_wifi_connections.assert_awaited_once_with(True)
        with self.assertRaises(ValueError):await device_operation(self.payload('wireless-off'),self.root)
    async def test_app_documents_write_remove_and_candidates(self):
        svc=manager();svc.stat.return_value={'st_size':3};key='b'*32;(self.root/'uploads').mkdir();(self.root/'uploads'/key).write_bytes(b'abc')
        with patch('pymobiledevice3.services.house_arrest.HouseArrestService.create',AsyncMock(return_value=svc)) as factory:
            r=await device_operation(self.payload('app-write',bundle='org.fixture.app',target='/Documents/test.txt',upload=key),self.root)
            factory.assert_awaited_once_with(self.ld,'org.fixture.app',documents_only=True);svc.set_file_contents.assert_awaited_once_with('/Documents/test.txt',b'abc');self.assertEqual(r['result']['sourceSha256'],hashlib.sha256(b'abc').hexdigest())
            await device_operation(self.payload('app-remove',bundle='org.fixture.app',target='/Documents/test.txt'),self.root);svc.rm_single.assert_awaited_once_with('/Documents/test.txt')
            with self.assertRaises(ValueError):await device_operation(self.payload('app-remove',bundle='org.fixture.app',target='/'),self.root)
        apps=manager();apps.get_apps.return_value={'org.allowed':{'UIFileSharingEnabled':True},'org.private':{},'org.dev':{'Entitlements':{'get-task-allow':True}}}
        with patch('pymobiledevice3.services.installation_proxy.InstallationProxyService',return_value=apps):
            r=await device_operation(self.payload('sandbox-apps'),self.root);self.assertEqual([a['bundle'] for a in r['result']],['org.allowed','org.dev'])
    async def test_launch_and_kill_exact_bundle(self):
        @contextlib.asynccontextmanager
        async def provider(*args):yield self.ld,{'mode':'fixture'}
        dvt=manager();proc=manager();proc.launch.return_value=77;proc.process_identifier_for_bundle_identifier.return_value=77
        with patch('ios_setup.developer_provider',provider),patch('pymobiledevice3.services.dvt.instruments.dvt_provider.DvtProvider',return_value=dvt),patch('pymobiledevice3.services.dvt.instruments.process_control.ProcessControl',return_value=proc):
            r=await device_operation(self.payload('app-launch',bundle='org.fixture.app'),self.root);self.assertEqual(r['result']['pid'],77);proc.launch.assert_awaited_once_with('org.fixture.app',kill_existing=False)
            await device_operation(self.payload('app-kill',bundle='org.fixture.app'),self.root);proc.kill.assert_awaited_once_with(77)
            proc.process_identifier_for_bundle_identifier.return_value=0
            with self.assertRaises(ValueError):await device_operation(self.payload('app-kill',bundle='org.fixture.app'),self.root)
    async def test_crash_collection_view_and_single_remove(self):
        svc=manager();svc.afc=manager();svc.ls.return_value=['/test.ips'];svc.afc.stat.return_value={'st_ifmt':'S_IFREG','st_size':16};svc.afc.get_file_contents.return_value=b'{"bug_type":109}'
        with patch('pymobiledevice3.services.crash_reports.CrashReportsManager',return_value=svc):
            r=await device_operation(self.payload('crash-collect'),self.root);svc.flush.assert_awaited_once();self.assertEqual(r['result']['files'],['/test.ips']);svc.afc.rm_single.assert_not_awaited()
            r=await device_operation(self.payload('crash-view',target='/test.ips'),self.root);self.assertIn('109',r['result']['text']);self.assertTrue((self.root/'device-operations'/r['id']/'device-file.bin').is_file())
            await device_operation(self.payload('crash-remove',target='/test.ips'),self.root);svc.afc.rm_single.assert_awaited_once_with('/test.ips')
            with self.assertRaises(ValueError):await device_operation(self.payload('crash-remove',target='/'),self.root)
    async def test_empty_directory_and_failed_confirmation(self):
        svc=manager();svc.stat.return_value={'st_ifmt':'S_IFDIR'};svc.listdir.return_value=['keep.txt']
        with patch('pymobiledevice3.services.afc.AfcService',return_value=svc):
            with self.assertRaises(ValueError):await device_operation(self.payload('rmdir',target='/folder'),self.root)
            svc.rm_single.assert_not_awaited();svc.listdir.return_value=[]
            await device_operation(self.payload('rmdir',target='/folder'),self.root);svc.rm_single.assert_awaited_once_with('/folder')
        with self.assertRaises(ValueError):await device_operation(self.payload('app-launch',bundle='org.fixture.app',confirmation='OTHER'),self.root)

if __name__=='__main__':unittest.main()
