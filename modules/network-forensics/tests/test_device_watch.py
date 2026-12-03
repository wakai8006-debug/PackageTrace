import asyncio
import pathlib
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'engine'))
from device_watch import DeviceWatch


class Watch(unittest.IsolatedAsyncioTestCase):
    async def test_adb_real_socket_connect_authorization_detach(self):
        monitor=DeviceWatch(lambda:port)
        advance=asyncio.Event()
        async def serve(reader,writer):
            size=int(await reader.readexactly(4),16)
            self.assertEqual(await reader.readexactly(size),b'host:track-devices-l')
            writer.write(b'OKAY');await writer.drain()
            for value in [b'TEST-ADB unauthorized model:Fixture',b'TEST-ADB device model:Fixture',b'']:
                writer.write(f'{len(value):04x}'.encode()+value);await writer.drain()
                await advance.wait();advance.clear()
            writer.close();await writer.wait_closed()
        server=await asyncio.start_server(serve,'127.0.0.1',0)
        port=server.sockets[0].getsockname()[1]
        task=asyncio.create_task(monitor.android())
        try:
            for revision,state in [(1,'unauthorized'),(2,'device'),(3,None)]:
                for _ in range(100):
                    if monitor.value['revision']>=revision:break
                    await asyncio.sleep(.01)
                self.assertEqual(monitor.value['revision'],revision)
                self.assertEqual(monitor.value['android'][0]['state'] if monitor.value['android'] else None,state)
                advance.set()
            with self.assertRaises(asyncio.IncompleteReadError):await task
        finally:
            task.cancel();server.close();await server.wait_closed()

    async def test_usbmux_subscription_initial_batch_and_disconnect(self):
        monitor=DeviceWatch(lambda:5037)
        mux=types.SimpleNamespace(devices=[],listen=AsyncMock(),close=AsyncMock())
        events=asyncio.Queue()
        async def receive():
            value=await events.get()
            if value is None:raise ConnectionError('detached service')
            mux.devices=value
        mux.receive_device_state_update=receive
        with patch('pymobiledevice3.usbmux.create_mux',AsyncMock(return_value=mux)):
            task=asyncio.create_task(monitor.ios())
            usb=types.SimpleNamespace(serial='PHONE',connection_type='USB')
            wifi=types.SimpleNamespace(serial='PHONE',connection_type='Network')
            events.put_nowait([usb,wifi]);await asyncio.sleep(.3)
            self.assertEqual(monitor.value['revision'],1)
            self.assertEqual(monitor.value['ios'],[{'id':'PHONE','name':'iPhone / iPad','connection':'USB'}])
            events.put_nowait([]);await asyncio.sleep(.03)
            self.assertEqual(monitor.value['ios'],[])
            events.put_nowait(None)
            with self.assertRaises(ConnectionError):await task
            mux.listen.assert_awaited_once();mux.close.assert_awaited_once()

    async def test_snapshot_revision_isolation_and_shutdown(self):
        class StubWatch(DeviceWatch):
            async def retry(self,channel,method):
                self.publish(channel,[], 'listening')
                await asyncio.Event().wait()
        monitor=StubWatch(lambda:5037)
        initial=monitor.snapshot();await asyncio.sleep(.04)
        current=monitor.snapshot();self.assertEqual(current['revision'],2)
        current['ios'].append({'id':'foreign'})
        self.assertEqual(monitor.snapshot()['ios'],[])
        self.assertGreaterEqual(current['revision'],initial['revision'])
        await asyncio.to_thread(monitor.close)
        self.assertFalse(monitor.thread.is_alive())
        with self.assertRaises(RuntimeError):monitor.snapshot()
