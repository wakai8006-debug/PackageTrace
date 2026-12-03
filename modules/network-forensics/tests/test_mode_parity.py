"""Channel contracts and list/export behavior; no claim of physical phone acceptance."""
import asyncio,json,pathlib,sys,tempfile,types,unittest
from unittest.mock import patch,AsyncMock
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'engine'))
from engine import Engine,KINDS
from devices import normalize_processes,packet_matches,discovery_error,discover
from diagnostics import find_profile,capture_diagnostics,matches_http

class ModeParity(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.engine=Engine(self.temp.name);self.store=self.engine.store
    def tearDown(self):self.engine.shutdown();self.temp.cleanup()
    def test_exact_modes_and_diagnostics_cannot_downgrade(self):
        self.assertEqual([v['name'] for v in KINDS.values()],['HTTPS代理抓包','IOS数据流抓包','数据流暴力抓包','HTTPS暴力抓包','Webkit抓包'])
        config=self.engine.validate({'kind':'diagnostics','device':'TEST-DEVICE','enableHar':False,'diagnosticPids':[12,13]})
        self.assertTrue(config['enableHar']);self.assertEqual(config['diagnosticPids'],[12,13])
        with self.assertRaises(ValueError):self.engine.validate({'kind':'diagnostics','device':'TEST-DEVICE','diagnosticPids':list(range(1,7))})
    def test_profile_and_normalized_process_contract(self):
        profile=find_profile({'ProfileMetadata':{'com.apple.cfnetwork':{'PayloadDisplayName':'CFNetwork Diagnostics'}}})
        self.assertEqual(profile['identifier'],'com.apple.cfnetwork')
        self.assertIsNone(find_profile({'ProfileMetadata':{'other':{'PayloadDisplayName':'Other'}}}))
        self.assertEqual(normalize_processes({'Payload':{'42':{'ProcessName':'Fixture'},'bad':{}}}),[{'pid':42,'name':'Fixture'}])
        packet=types.SimpleNamespace(pid=42,comm='Fixture')
        self.assertTrue(packet_matches(packet,'42'));self.assertTrue(packet_matches(packet,''));self.assertFalse(packet_matches(packet,'41'))
    def test_discovery_failure_keeps_other_channels_and_reason(self):
        from pymobiledevice3.exceptions import ConnectionFailedToUsbmuxdError
        problem=ConnectionFailedToUsbmuxdError()
        with patch('pymobiledevice3.usbmux.list_devices',AsyncMock(side_effect=problem)),patch('devices.adb_devices',return_value=[]),patch('frida.enumerate_devices',return_value=[types.SimpleNamespace(id='local',name='Local',type='local')]):
            result=asyncio.run(discover(self.temp.name))
        self.assertEqual(result['channels']['ios']['state'],'unavailable')
        self.assertIn('Apple 设备服务',result['channels']['ios']['message'])
        self.assertEqual(result['channels']['android']['state'],'no_devices')
        self.assertEqual(result['channels']['frida']['state'],'ready')
        self.assertIn('超时',discovery_error('ios',TimeoutError()))
        self.assertEqual(discovery_error('frida',RuntimeError()),'RuntimeError')
    def test_missing_profile_fails_before_http_channel(self):
        async def run():
            key=self.store.create('diagnostics',{'device':'TEST-DEVICE','enableHar':True})['id']
            c=types.SimpleNamespace(config={'device':'TEST-DEVICE','enableHar':True},store=self.store,key=key)
            manager=AsyncMock();manager.__aenter__.return_value=object()
            with patch('diagnostics.lockdown',AsyncMock(return_value=manager)),patch('diagnostics.profile_status',AsyncMock(return_value={'profileInstalled':False})),patch('pymobiledevice3.services.dvt.instruments.dvt_provider.DvtProvider') as dvt:
                with self.assertRaisesRegex(ValueError,'缺少 CFNetwork'):await capture_diagnostics(c)
                dvt.assert_not_called()
        asyncio.run(run())
    def test_http_filters_tree_and_non_destructive_clear(self):
        key=self.store.create('proxy',{})['id']
        for path,method in [('/a','GET'),('/a','POST'),('/b','GET')]:
            data={'type':'http','har':{'request':{'method':method,'url':'https://fixture.invalid'+path},'response':{'content':{'mimeType':'application/json'}}}}
            self.store.append(key,data)
        self.assertEqual(self.store.records(key,url='*/a',contentType='*json*')['total'],2)
        self.assertEqual(self.store.records(key,urlExact='https://fixture.invalid/a')['total'],2)
        self.assertEqual(self.store.url_tree(key)['groups'][0]['count'],3)
        self.assertFalse(matches_http(data,{'urlFilter':'*/a'}));self.assertTrue(matches_http(data,{'urlFilter':'*/b','methodFilter':'GET'}))
        self.store.clear_view(key);self.assertEqual(self.store.records(key)['total'],0)
        self.store.append(key,{'type':'event','summary':'after clear'});self.assertEqual(self.store.records(key)['total'],1)
        exported=json.loads(self.store.export_array(key).read_text('utf-8'));self.assertEqual(len(exported),4)
        self.assertEqual(sum(v['excluded'] for v in exported),3)
        self.store.restore_view(key);self.assertEqual(self.store.records(key)['total'],4)

if __name__=='__main__':unittest.main(verbosity=2)
