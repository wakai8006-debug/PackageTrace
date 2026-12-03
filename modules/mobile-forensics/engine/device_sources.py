"""Capability-based acquisition sources; identity and pixels are separate claims."""
import base64
import copy
import re
import threading
import time
import uuid

from window_source import list_windows, same_window, capture_preview, crop_rect

ADB_CAPS = dict(preview=True, screenshot=True, record=True, chat=True, control=True,
                autoScroll=True, displayPower=True, apps=True)
WINDOW_CAPS = dict(preview=True, screenshot=True, record=True, chat=True, control=False,
                   autoScroll=False, displayPower=False, apps=False)


class DeviceSources:
    def __init__(self, engine):
        self.engine = engine; self.lock = threading.RLock()
        self.windows = {}; self.previews = {}; self.profiles = {}; self.controls = {}
        self.identities = {}

    def identity(self, serial):
        """Read identification only from an authorized, explicitly selected source."""
        device=self.require(serial)
        if device.get('sourceType')=='windows-mirror':
            return {'model':device['model'],'platform':device['platform'],'identitySource':'operator',
                    'osVersion':device['provenance'].get('osVersion','')}
        with self.lock:
            cached=self.identities.get(serial)
            if cached and time.monotonic()-cached[0]<60: return copy.deepcopy(cached[1])
        identity={'model':device.get('model',''),'platform':'android-adb','identitySource':'adb','manufacturer':'','brand':'','osVersion':''}
        try:
            text=self.engine.adb.run(serial,'shell','getprop',timeout=3)
            props=dict(re.findall(r'^\[([^\]\r\n]+)\]: \[([^\]\r\n]*)\]$',text,re.M))
            for name,key in [('model','ro.product.model'),('manufacturer','ro.product.manufacturer'),('brand','ro.product.brand'),('osVersion','ro.build.version.release')]:
                if props.get(key):identity[name]=props[key][:160]
            # Manufacturer alone cannot distinguish Android, EMUI and HarmonyOS.
            identity['systemLabel']='Android '+identity['osVersion'] if identity['osVersion'] else 'ADB 兼容系统'
            if any(x in (identity['brand']+' '+identity['manufacturer']).lower() for x in ('huawei','honor')):
                identity['systemLabel']='华为 / 荣耀 · ADB 兼容系统（具体系统请在手机核对）'
        except (ValueError,OSError):
            identity['systemLabel']='ADB 兼容系统';identity['identityNote']='型号信息暂不可读，可继续确认画面'
        with self.lock:self.identities[serial]=(time.monotonic(),identity)
        return copy.deepcopy(identity)

    def enumerate(self, refresh_routes=False):
        rows = []; error = ''
        try:
            rows = [{**r, 'platform':'android-adb', 'sourceType':'scrcpy', 'capabilities':dict(ADB_CAPS)}
                    for r in self.engine.adb.devices(refresh_routes=refresh_routes)]
        except ValueError as exc: error = str(exc)
        with self.lock:
            for item in self.profiles.values():
                row = copy.deepcopy(item)
                try: same_window(item['window']); row['state'] = 'device'
                except ValueError: row['state'] = 'offline'
                rows.append(row)
        # Optional ADB failure cannot hide a working iPhone/Harmony window source.
        if error and not rows: raise ValueError(error)
        return rows

    def require(self, serial):
        if not isinstance(serial, str): raise ValueError('采集来源无效')
        if not serial.startswith('window:'): return self.engine.adb.require(serial)
        with self.lock:
            profile = self.profiles.get(serial)
            if not profile: raise ValueError('外部投屏来源已失效，请在连接设置中重新接入')
            same_window(profile['window']); return copy.deepcopy(profile)

    def capability(self, serial, capability):
        row = self.require(serial)
        if not row.get('capabilities', ADB_CAPS).get(capability, False):
            raise ValueError('此通道尚未连接相应控制能力。自动翻页需先连接 iPhone WDA 或鸿蒙 HDC，再试翻一页；仅有投屏画面不能自动操作手机')
        return row

    def candidates(self):
        with self.lock:
            self.windows = {uuid.uuid4().hex:r for r in list_windows()}
            self.previews.clear()
            return [{'token':k, 'title':v['title'], 'pid':v['pid'], 'minimized':v['minimized']} for k,v in self.windows.items()]

    def preview(self, token):
        with self.lock:
            identity = self.windows.get(token)
            if not identity: raise ValueError('窗口列表已更新，请重新选择')
        raw, size = capture_preview(identity)
        receipt = uuid.uuid4().hex
        with self.lock:
            self.previews = {receipt:dict(window=copy.deepcopy(identity), size=size, created=time.monotonic())}
        return {'receipt':receipt, 'width':size[0], 'height':size[1], 'image':'data:image/png;base64,'+base64.b64encode(raw).decode('ascii')}

    def register(self, options):
        with self.engine.lock, self.lock:
            capture = self.engine.capture
            if (self.engine.chats and self.engine.chats.active()) or any(t.is_alive() for t in self.engine.threads.values()) or (capture and capture.session and not capture.session.cleaned.is_set()):
                raise ValueError('请先结束当前采集并断开预览，再更换采集来源')
            preview = self.previews.get(options.get('receipt'))
            if not preview or time.monotonic()-preview['created'] > 600: raise ValueError('选区预览已过期，请重新读取窗口')
            platform = options.get('platform')
            if platform not in ('ios', 'harmony-next', 'harmony-adb', 'android'): raise ValueError('请选择手机平台')
            fields = {}
            for name in ('model', 'osVersion', 'deviceIdentifier', 'mirrorSoftware'):
                value = options.get(name, '')
                if not isinstance(value, str) or len(value) > 160: raise ValueError('设备信息格式无效或过长')
                fields[name] = value.strip()
            if not fields['model'] or not fields['mirrorSoftware']: raise ValueError('请填写设备型号和投屏软件名称，便于追溯采集来源')
            if options.get('confirmedFullScreen') is not True: raise ValueError('请确认选区包含完整手机屏幕')
            same_window(preview['window'])
            x,y,w,h = crop_rect(options.get('crop'), *preview['size'])
            from automation_control import connect
            controller, control_info = connect(options.get('automation',{'kind':'none'}),platform,(w,h))
            capabilities=dict(WINDOW_CAPS)
            if controller:
                capabilities.update(autoScroll=True,scrollControl=True,requiresScrollCheck=True)
            # A new source must always be explicitly selected; don't bind by title.
            serial = 'window:'+uuid.uuid4().hex
            provenance = {'source':'windows-mirror', 'platform':platform, 'identitySource':'operator', **fields,
                          'window':copy.deepcopy(preview['window']), 'windowSize':list(preview['size']),
                          'crop':dict(x=x,y=y,width=w,height=h), 'fullPhoneScreenConfirmedByOperator':True,
                          'computerEncoded':True, 'encoder':'libx264 / yuv420p / CRF 16',
                          'timestampSource':'Windows Graphics Capture / computer clock', 'audio':False,
                          'automation':control_info,
                          'limitation':'外部投屏窗口选区；设备身份由操作者填写，未通过 USB 验证；不能判断投屏软件是否显示冻结画面或错接设备。'}
            profile = {'serial':serial, 'model':fields['model'], 'state':'device', 'platform':platform,
                       'sourceType':'windows-mirror', 'connection':'window', 'capabilities':capabilities,
                       'window':copy.deepcopy(preview['window']), 'windowSize':list(preview['size']),
                       'crop':dict(x=x,y=y,width=w,height=h), 'provenance':provenance}
            self.profiles = {serial:profile}; self.controls={serial:controller} if controller else {}; self.previews.clear()
            return copy.deepcopy(profile)
