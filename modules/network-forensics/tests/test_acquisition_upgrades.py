import asyncio,base64,json,pathlib,sys,tempfile,time,types,unittest
from unittest.mock import patch,AsyncMock
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'engine'))
from storage import Store
from advanced_filter import DisplayFilter
from ios_setup import inspect_setup,developer_provider,transport_plan

class AdvancedQueries(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(self.temp.name);self.key=self.store.create('proxy',{})['id']
        for path,status in [('/api/12',200),('/api/34',500),('/other',404)]:
            self.store.append(self.key,{'type':'http','pid':42,'har':{'request':{'url':'https://example.invalid'+path,'method':'GET'},'response':{'status':status,'content':{'text':base64.b64encode('中文消息 abc123'.encode()).decode(),'encoding':'base64'}}}})
    def tearDown(self):self.temp.cleanup()
    def query(self,*rules,mode='all',**kwargs):return self.store.records(self.key,advanced=json.dumps({'mode':mode,'rules':[{'field':f,'op':o,'value':v} for f,o,v in rules]}),**kwargs)
    def test_and_or_exclusion_decoded_bodies_and_numeric(self):
        self.assertEqual(self.query(('url','regex',r'/api/\d+$'),('status','gte','400'))['total'],1)
        self.assertEqual(self.query(('url','contains','other'),('status','equals','200'),mode='any')['total'],2)
        self.assertEqual(self.query(('url','not_regex',r'/api/'),('responseBody','regex',r'中文.*abc\d+'))['total'],1)
        self.assertEqual(self.query(('pid','equals','42'),('url','glob','*/API/*'))['total'],2)
        self.assertEqual(self.query(('status','equals','200'),('status','equals','500'),mode='any',status='5xx')['total'],1)
        before=[self.store.record(self.key,r['id'])['data'] for r in self.store.records(self.key)['items']]
        result=self.query(('url','not_contains','other'));self.store.exclude(self.key,[result['items'][0]['id']])
        self.assertEqual(self.query(('url','not_contains','other'))['total'],1)
        self.assertEqual([self.store.record(self.key,r['id'])['data'] for r in self.store.records(self.key,include_excluded=True)['items']],before)
    def test_validation_timeout_and_sql_safety(self):
        for spec in ['not-json',{'mode':'xor'},{'rules':[{'field':'url','op':'regex','value':'['}]},{'rules':[{'field':'url','op':'gte','value':'2'}]},{'rules':[{}]*13}]:
            with self.assertRaises(ValueError):self.store.records(self.key,advanced=spec)
        self.assertEqual(self.query(('url','equals',"' OR 1=1 --"))['total'],0)
        p=DisplayFilter({'rules':[{'field':'summary','op':'regex','value':'(a+)+$'}]})
        started=time.monotonic()
        with self.assertRaises(TimeoutError):p(json.dumps({'summary':'a'*100000+'!'}))
        self.assertLess(time.monotonic()-started,1)
        self.assertIn('筛选耗时过长',p.error)
        self.store.append(self.key,{'type':'event','summary':'a'*100000+'!'})
        with self.assertRaisesRegex(ValueError,'筛选耗时过长'):self.query(('summary','regex','(a+)+$'))
        self.assertEqual(self.store.records(self.key)['total'],4)
    def test_endpoint_fields_and_case(self):
        self.store.append(self.key,{'type':'tls','remoteAddress':'2001:db8::2','remotePort':443,'connectionId':'socket:1','addressStatus':'resolved'})
        rows=self.query(('remoteAddress','equals','2001:db8::2'),('remotePort','equals','443'))
        self.assertEqual(rows['total'],1);self.assertEqual(rows['items'][0]['columns']['connectionId'],'socket:1')
        self.assertFalse(DisplayFilter({'rules':[{'field':'url','op':'contains','value':'API','caseSensitive':True}]})(json.dumps({'har':{'request':{'url':'https://test/api'}}})))

class IosSetup(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory()
    def tearDown(self):self.temp.cleanup()
    def mock_device(self,paired=True,v='18.0'):
        ld=types.SimpleNamespace(paired=paired,product_version=v,product_type='iPhoneFixture',short_info={'DeviceName':'取证测试'},get_developer_mode_status=AsyncMock(return_value=True))
        cm=AsyncMock();cm.__aenter__.return_value=ld
        return ld,cm
    def test_driver_missing_and_unpaired_are_explicit(self):
        from pymobiledevice3.exceptions import ConnectionFailedToUsbmuxdError
        with patch('ios_setup.apple_services',return_value=[]),patch('pymobiledevice3.usbmux.list_devices',AsyncMock(side_effect=ConnectionFailedToUsbmuxdError())):
            r=asyncio.run(inspect_setup({'device':'FIXTURE','kind':'pcap'},self.temp.name))
        self.assertEqual(r['next'],'driver');self.assertFalse(r['ready']);self.assertFalse(r['channelVerified'])
        ld,cm=self.mock_device(False)
        with patch('ios_setup.apple_services',return_value=[]),patch('pymobiledevice3.usbmux.list_devices',AsyncMock(return_value=[types.SimpleNamespace(serial='FIXTURE',connection_type='USB')])),patch('ios_setup.lockdown',AsyncMock(return_value=cm)) as create:
            r=asyncio.run(inspect_setup({'device':'FIXTURE','kind':'diagnostics'},self.temp.name))
        self.assertEqual(r['next'],'trust');self.assertFalse(create.call_args.kwargs.get('pair',False));ld.get_developer_mode_status.assert_not_awaited()
    def test_steps_are_specific_to_capture_kind(self):
        ld,cm=self.mock_device();image=AsyncMock();image.__aenter__.return_value.is_image_mounted=AsyncMock(return_value=True)
        with patch('ios_setup.apple_services',return_value=[]),patch('pymobiledevice3.usbmux.list_devices',AsyncMock(return_value=[types.SimpleNamespace(serial='FIXTURE',connection_type='USB')])),patch('ios_setup.lockdown',AsyncMock(return_value=cm)),patch('diagnostics.profile_status',AsyncMock(return_value={'profileInstalled':False})),patch('pymobiledevice3.services.mobile_image_mounter.MobileImageMounterService',return_value=image):
            simple=asyncio.run(inspect_setup({'device':'FIXTURE','kind':'pcap'},self.temp.name))
            diagnostic=asyncio.run(inspect_setup({'device':'FIXTURE','kind':'diagnostics'},self.temp.name))
        self.assertTrue(simple['ready']);self.assertNotIn('developer',[c['id'] for c in simple['checks']])
        self.assertEqual(diagnostic['next'],'profile');self.assertEqual(diagnostic['transport'],'userspace-usb')
    def test_transport_version_and_wrong_device_cleanup(self):
        self.assertEqual([transport_plan(v) for v in ['16.6','17.0','17.3.1','17.4','18.2','26.0']],['lockdown','legacy-rsd','legacy-rsd','userspace-usb','userspace-usb','userspace-usb'])
        self.assertEqual(transport_plan('18.0',True),'manual-rsd')
        async def run():
            cm=AsyncMock();cm.__aenter__.return_value=types.SimpleNamespace(udid='ANOTHER')
            with patch('pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel',return_value=cm) as ctor:
                with self.assertRaisesRegex(ValueError,'设备不一致'):
                    async with developer_provider(types.SimpleNamespace(product_version='18.0'),{'device':'FIXTURE'}):pass
                ctor.assert_called_once_with(serial='FIXTURE',autopair=False,remotepairing_fallback=False)
            cm.__aexit__.assert_awaited_once()
        asyncio.run(run())
    def test_tunnel_lifetime_and_legacy_no_silent_privilege_change(self):
        async def run():
            cm=AsyncMock();cm.__aenter__.return_value=types.SimpleNamespace(udid='FIXTURE')
            with patch('pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel',return_value=cm):
                with self.assertRaisesRegex(RuntimeError,'cancel fixture'):
                    async with developer_provider(types.SimpleNamespace(product_version='18.0'),{'device':'FIXTURE'}) as (provider,transport):
                        self.assertTrue(transport['owned']);raise RuntimeError('cancel fixture')
            cm.__aexit__.assert_awaited_once()
            with patch('pymobiledevice3.tunneld.api.get_tunneld_device_by_udid',AsyncMock(return_value=None)),patch('ios_setup.is_admin',return_value=False):
                with self.assertRaisesRegex(ValueError,'管理员权限'):
                    async with developer_provider(types.SimpleNamespace(product_version='17.3'),{'device':'FIXTURE'}):pass
        asyncio.run(run())

if __name__=='__main__':unittest.main()
