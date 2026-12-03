"""Explicit control channels paired with a separately verified phone picture.

No package installation, credential import, app launch or device unlock happens
here. Commands are bounded gestures to one selected HDC target/WDA session.
"""
import json
import math
import re
import subprocess
import threading
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import URLError


def dimensions(width, height):
    if any(type(n) not in (int, float) or not math.isfinite(n) or not 100 <= n <= 8192 for n in (width,height)):
        raise ValueError('控制通道未提供有效屏幕尺寸')
    return int(width), int(height)


def check_ratio(size, picture):
    if abs((size[0]/size[1])/(picture[0]/picture[1])-1) > .04:
        raise ValueError('控制设备与投屏画面比例不一致，请核对设备、方向和完整屏幕选区')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('控制接口发生重定向，已停止；请使用本机转发后的 WDA 地址')


class WdaControl:
    kind = 'ios-wda'

    def __init__(self, config):
        address=str(config.get('url','')).strip()
        url=urlsplit(address)
        if url.scheme!='http' or url.hostname not in ('127.0.0.1','localhost','::1') or url.username or url.password or url.path not in ('','/') or url.query or url.fragment:
            raise ValueError('请填写本机转发后的 WDA 地址，例如 http://127.0.0.1:8100')
        try:
            if not url.port or not 1 <= url.port <= 65535: raise ValueError()
        except ValueError: raise ValueError('WDA 地址需要有效端口')
        self.url=address.rstrip('/');self.session=str(config.get('sessionId',''))
        self.http=build_opener(ProxyHandler({}), NoRedirect())
        self.lock=threading.Lock();self.initial_size=None

    def request(self, path, payload=None):
        body=json.dumps(payload).encode() if payload is not None else None
        try:
            with self.http.open(Request(self.url+path,data=body,headers={'Content-Type':'application/json'}),timeout=8) as response:
                raw=response.read(1024*1024+1)
                if len(raw)>1024*1024: raise ValueError('WDA 响应过大')
                result=json.loads(raw)
        except (URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError('WDA 控制连接失败，请检查已签名组件是否运行及本机端口转发；没有重复发送手势') from exc
        if not isinstance(result,dict): raise ValueError('WDA 响应格式无效')
        value=result.get('value')
        if result.get('status',0) not in (0,None) or isinstance(value,dict) and value.get('error'):
            raise ValueError('WDA 拒绝操作：'+str(value.get('message',value) if isinstance(value,dict) else value)[:200])
        return result

    def path(self, suffix):
        if not re.fullmatch(r'[a-zA-Z0-9-]{1,128}',self.session): raise ValueError('WDA 会话标识无效，请重新连接控制')
        return '/session/'+self.session+suffix

    def size(self):
        value=self.request(self.path('/window/size')).get('value')
        if not isinstance(value,dict): raise ValueError('WDA 未返回屏幕尺寸')
        return dimensions(value.get('width'),value.get('height'))

    def probe(self, picture):
        status=self.request('/status');value=status.get('value') or {}
        if not isinstance(value,dict) or not isinstance(value.get('os'),dict): raise ValueError('该端口不是可用的 iOS WDA 服务')
        if not self.session:
            self.session=status.get('sessionId') or value.get('sessionId') or ''
        if not self.session:
            created=self.request('/session',{'capabilities':{'alwaysMatch':{}}})
            self.session=created.get('sessionId') or (created.get('value') or {}).get('sessionId') or ''
        self.initial_size=self.size();check_ratio(self.initial_size,picture)
        return {'kind':self.kind,'endpoint':self.url,'sessionId':self.session,'screenSize':list(self.initial_size),
                'deviceOs':value.get('os'), 'input':'WDA coordinate drag', 'binding':'operator-confirmed'}

    def swipe(self, picture, x, start, end, stop):
        with self.lock:
            if stop.is_set(): return
            size=self.size();check_ratio(size,picture)
            if self.initial_size and size!=self.initial_size: raise ValueError('iPhone 屏幕方向或尺寸改变，请重新连接控制并试翻页')
            if stop.is_set(): return
            # WDA uses logical points, never the pixels of a scaled preview.
            self.request(self.path('/wda/dragfromtoforduration'),{
                'fromX':round(x/picture[0]*(size[0]-1)), 'toX':round(x/picture[0]*(size[0]-1)),
                'fromY':round(start/picture[1]*(size[1]-1)), 'toY':round(end/picture[1]*(size[1]-1)), 'duration':.1})


class HdcControl:
    kind='harmony-hdc'

    def __init__(self, config):
        file=Path(str(config.get('path',''))).expanduser()
        if not file.is_absolute() or not file.is_file() or file.suffix.lower()!='.exe':
            raise ValueError('请选择 DevEco/设备 SDK 提供的 hdc.exe 完整路径')
        self.binary=str(file.resolve());self.target=str(config.get('target',''))
        if not re.fullmatch(r'[a-zA-Z0-9._:-]{1,160}',self.target) or self.target.startswith('-'):
            raise ValueError('请选择一个已授权的 HDC 设备编号')
        self.screen=dimensions(config.get('width'),config.get('height'));self.lock=threading.Lock()

    def run(self, *args):
        try:
            result=subprocess.run([self.binary,*args],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,encoding='utf-8',errors='replace',timeout=8,creationflags=0x08000000)
        except (OSError,subprocess.TimeoutExpired) as exc: raise ValueError('HDC 控制连接失败或超时；没有重复发送手势') from exc
        output=(result.stdout+'\n'+result.stderr).strip()
        if result.returncode or re.search(r'(?i)\b(error|fail|failed|not found|unauthorized|permission denied)\b',output):
            raise ValueError('HDC 操作失败：'+output[:250])
        return output

    def probe(self, picture):
        targets=self.run('list','targets')
        if self.target not in [line.strip().split()[0] for line in targets.splitlines() if line.strip()]:
            raise ValueError('所选 HDC 设备未连接或尚未授权')
        help_text=self.run('-t',self.target,'shell','uitest','uiInput','help')
        if 'swipe' not in help_text: raise ValueError('该鸿蒙设备未提供 UITest 滑动能力；不能开启自动翻页')
        check_ratio(self.screen,picture)
        return {'kind':self.kind,'target':self.target,'screenSize':list(self.screen),'screenSizeSource':'operator',
                'input':'HDC UITest swipe','binding':'operator-confirmed'}

    def swipe(self, picture, x, start, end, stop):
        with self.lock:
            if stop.is_set(): return
            check_ratio(self.screen,picture)
            w,h=self.screen
            points=[round(x/picture[0]*(w-1)),round(start/picture[1]*(h-1)),round(x/picture[0]*(w-1)),round(end/picture[1]*(h-1))]
            self.run('-t',self.target,'shell','uitest','uiInput','swipe',*map(str,points),'600')


def connect(config, platform, picture):
    if not isinstance(config,dict): raise ValueError('控制连接参数无效')
    kind=config.get('kind','none')
    if kind=='none': return None,{'kind':'none'}
    if config.get('sameDeviceConfirmed') is not True: raise ValueError('请核对控制通道与所选投屏窗口来自同一台手机')
    if kind=='ios-wda' and platform=='ios': control=WdaControl(config)
    elif kind=='harmony-hdc' and platform=='harmony-next': control=HdcControl(config)
    else: raise ValueError('控制通道与选择的手机平台不匹配')
    return control,control.probe(picture)
