"""Read-only USBMux / ADB subscriptions. One monitor per module process."""
import asyncio
import copy
import threading


def parse_adb(raw):
    devices = []
    for line in raw.decode('utf-8', errors='replace').splitlines():
        fields = line.split()
        if len(fields) < 2:
            continue
        name = next((v.split(':', 1)[1] for v in fields[2:] if v.startswith('model:')), fields[0])
        devices.append({'id': fields[0], 'state': fields[1], 'name': name})
    return devices


class DeviceWatch:
    def __init__(self, adb_port):
        self.adb_port = adb_port
        self.condition = threading.Condition()
        self.value = {'revision': 0, 'ios': [], 'android': [], 'channels': {}}
        self.loop = None
        self.task = None
        self.closed = False
        self.thread = None

    def publish(self, channel, items, state='listening', error=''):
        # A phone may have USB and wireless records with the same serial.
        unique = {}
        for item in items:
            old = unique.get(item['id'])
            if old is None or item.get('connection') == 'USB':
                unique[item['id']] = item
        items = sorted(unique.values(), key=lambda x: x['id'])
        info = {'state': state, 'message': error}
        with self.condition:
            if self.value[channel] == items and self.value['channels'].get(channel) == info:
                return
            self.value[channel] = items
            self.value['channels'][channel] = info
            self.value['revision'] += 1
            self.condition.notify_all()

    def snapshot(self, after=-1, wait=0):
        with self.condition:
            if self.closed:
                raise RuntimeError('设备监听已结束')
            if self.thread is None:
                self.thread = threading.Thread(target=self.run, daemon=True, name='network-device-watch')
                self.thread.start()
            if self.value['revision'] == after:
                self.condition.wait_for(lambda: self.closed or self.value['revision'] != after, min(10, max(0, wait)))
            return copy.deepcopy(self.value)

    async def ios(self):
        from pymobiledevice3.usbmux import create_mux
        mux = await asyncio.wait_for(create_mux(), 4)
        initial = True
        async def initial_snapshot():
            nonlocal initial
            await asyncio.sleep(.2)
            initial = False
            self.publish('ios', [{'id': d.serial, 'name': 'iPhone / iPad', 'connection': d.connection_type} for d in mux.devices])
        flush = None
        try:
            await asyncio.wait_for(mux.listen(), 4)
            flush = asyncio.create_task(initial_snapshot())
            while True:
                await mux.receive_device_state_update()
                if not initial:
                    self.publish('ios', [{'id': d.serial, 'name': 'iPhone / iPad', 'connection': d.connection_type} for d in mux.devices])
        finally:
            if flush:
                flush.cancel()
            await mux.close()

    async def android(self):
        port = await asyncio.to_thread(self.adb_port)
        reader, writer = await asyncio.wait_for(asyncio.open_connection('127.0.0.1', port), 4)
        try:
            command = b'host:track-devices-l'
            writer.write(f'{len(command):04x}'.encode() + command)
            await writer.drain()
            if await asyncio.wait_for(reader.readexactly(4), 4) != b'OKAY':
                raise ValueError('ADB 不支持设备变化监听，请使用刷新设备')
            while True:
                size = int(await reader.readexactly(4), 16)
                self.publish('android', parse_adb(await reader.readexactly(size)))
        finally:
            writer.close()
            await writer.wait_closed()

    async def retry(self, channel, method):
        from devices import discovery_error
        while True:
            try:
                await method()
                raise ConnectionError('设备服务监听已断开')
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.publish(channel, [], 'unavailable', discovery_error(channel, exc))
                await asyncio.sleep(5)

    async def listen(self):
        self.loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        if self.closed:
            return
        await asyncio.gather(self.retry('ios', self.ios), self.retry('android', self.android))

    def run(self):
        try:
            asyncio.run(self.listen())
        except asyncio.CancelledError:
            pass

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()
        if self.loop and self.task and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.task.cancel)
        if self.thread:
            self.thread.join(timeout=6)
