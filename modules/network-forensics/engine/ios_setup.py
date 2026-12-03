"""Read-only onboarding checks and task-owned developer transports."""
import asyncio
import contextlib
import ipaddress
import os
from packaging.version import Version,InvalidVersion
from devices import lockdown,discovery_error

APPLE_SUPPORT='https://support.apple.com/zh-cn/guide/devices-windows/welcome/windows'
PROFILE_PAGE='https://developer.apple.com/feedback-assistant/profiles-and-logs/'

def version(value):
    try:return Version(str(value))
    except InvalidVersion:raise ValueError('无法识别设备系统版本，请重新连接后检查')

def is_admin():
    if os.name=='nt':
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    return os.geteuid()==0

def apple_services():
    if os.name!='nt':return []
    import psutil
    result=[]
    try:
        for svc in psutil.win_service_iter():
            info=svc.as_dict()
            if 'apple mobile device' in (info.get('name','')+' '+info.get('display_name','')).lower():
                result.append({'name':info['name'],'status':info['status']})
    except (OSError,psutil.Error):pass
    return result

def transport_plan(product_version,manual=False):
    if manual:return 'manual-rsd'
    v=version(product_version)
    return 'lockdown' if v<Version('17.0') else 'userspace-usb' if v>=Version('17.4') else 'legacy-rsd'

@contextlib.asynccontextmanager
async def developer_provider(ld,config):
    """The caller owns this scope; failure, stop and device disconnect close it."""
    device=config['device'];mode=transport_plan(ld.product_version,bool(config.get('rsdHost')))
    async with contextlib.AsyncExitStack() as stack:
        if mode=='lockdown':yield ld,{'mode':mode,'owned':False};return
        if mode=='manual-rsd':
            from pymobiledevice3.remote.remote_service_discovery import RemoteServiceDiscoveryService
            host=str(ipaddress.ip_address(config['rsdHost']));port=int(config.get('rsdPort',58783))
            if not 1<=port<=65535:raise ValueError('RSD 端口无效')
            provider=await stack.enter_async_context(RemoteServiceDiscoveryService((host,port)))
        elif mode=='userspace-usb':
            from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel
            provider=await stack.enter_async_context(UserspaceRsdTunnel(serial=device,autopair=False,remotepairing_fallback=False))
        else:
            from pymobiledevice3.tunneld.api import get_tunneld_device_by_udid
            try:provider=await asyncio.wait_for(get_tunneld_device_by_udid(device),5)
            except Exception:provider=None
            if provider is not None:
                stack.push_async_callback(provider.close);mode='existing-local-tunnel'
            else:
                if not is_admin():raise ValueError('iOS 17.0–17.3 的自动隧道需要管理员权限和 Apple 网络驱动。请结束当前任务，以管理员身份重新打开包迹；或展开隧道设置填写已有 RSD 地址。')
                from pymobiledevice3.remote.utils import get_rsds
                from pymobiledevice3.remote.tunnel_service import create_core_device_tunnel_service_using_rsd,start_tunnel,TunnelProtocol
                from pymobiledevice3.remote.remote_service_discovery import RemoteServiceDiscoveryService
                rsds=await get_rsds(bonjour_timeout=3,udid=device)
                for rsd in rsds:stack.push_async_callback(rsd.close)
                matches=[rsd for rsd in rsds if rsd.udid==device]
                if not matches:raise ValueError('未发现选定 iPhone 的 RSD 接口。请确认 Apple 网络驱动、USB 连接和开发者模式；也可填写已有隧道。')
                service=await create_core_device_tunnel_service_using_rsd(matches[0],autopair=False)
                stack.push_async_callback(service.close)
                tunnel=await stack.enter_async_context(start_tunnel(service,protocol=TunnelProtocol.QUIC))
                provider=await stack.enter_async_context(RemoteServiceDiscoveryService((tunnel.address,tunnel.port)))
                mode='owned-kernel-tunnel'
        if provider.udid!=device:raise ValueError('隧道设备与所选设备不一致，已关闭本次连接')
        yield provider,{'mode':mode,'owned':mode in ('userspace-usb','owned-kernel-tunnel'),'device':device}

async def inspect_setup(p,root):
    from pymobiledevice3.usbmux import list_devices
    report={'device':str(p.get('device') or ''),'kind':p.get('kind','diagnostics'),'checks':[],
            'services':await asyncio.to_thread(apple_services),'checkedOnly':True,'channelVerified':False}
    if report['kind'] not in ('pcap','diagnostics','inspector'):raise ValueError('此方式不需要 iPhone 接入检查')
    def add(key,title,state,message,action=None):
        item={'id':key,'title':title,'state':state,'message':message}
        if action:item['action']=action
        report['checks'].append(item)
    def finish():
        report['next']=next((x['id'] for x in report['checks'] if x['state'] in ('blocked','unknown')),None)
        report['ready']=report['next'] is None
        return report
    try:found=await asyncio.wait_for(list_devices(),4)
    except Exception as ex:
        add('driver','安装 Apple 设备支持','blocked',discovery_error('ios',ex)+' 安装或修复 Apple Devices 后重新检查。','apple-help');return finish()
    add('driver','Apple 设备服务','passed','已连接 Apple 设备服务。')
    match=next((d for d in found if d.serial==report['device']),None)
    if match is None:
        add('usb','连接并选择 iPhone','blocked','用支持传输的数据线连接、解锁手机，再刷新并选择对应设备。');return finish()
    add('usb','USB / 设备连接','passed',str(match.connection_type)+' · '+match.serial)
    try:
        async with await lockdown(report['device'],root) as ld:
            report['info']={'name':ld.short_info.get('DeviceName','iPhone'),'version':ld.product_version,'model':ld.product_type}
            if not ld.paired:
                add('trust','解锁并信任电脑','blocked','保持手机解锁，点击“请求配对”，再在手机上点“信任”并输入锁屏密码。','pair');return finish()
            add('trust','手机信任授权','passed','已验证当前手机的配对会话。')
            if report['kind']=='pcap':
                add('channel','开始采集','passed','此方式使用 USB 原始包服务，无需诊断描述文件或开发者隧道。实际通道在启动时连接。');return finish()
            if report['kind']=='inspector':
                add('inspector','打开网页检查器','unknown','在手机设置中找到 Safari → 高级 → 网页检查器并开启，打开目标网页，再点“读取页面”。第三方 App 需允许检查。','targets');return finish()
            v=version(ld.product_version);report['transport']=transport_plan(ld.product_version,bool(p.get('rsdHost')))
            if v>=Version('16.0'):
                try:enabled=await asyncio.wait_for(ld.get_developer_mode_status(),5)
                except Exception:enabled=None
                add('developer','开启开发者模式','passed' if enabled else 'blocked' if enabled is False else 'unknown',
                    '开发者模式已开启。' if enabled else '手机：设置 → 隐私与安全性 → 开发者模式，开启后按提示重启并确认。未看到开关时点击“显示开发者模式”。','developer-reveal' if not enabled else None)
            from diagnostics import profile_status
            try:
                profile=await asyncio.wait_for(profile_status(ld),6)
                add('profile','安装 CFNetwork 描述文件','passed' if profile['profileInstalled'] else 'blocked',
                    '已发现 CFNetwork Diagnostics。' if profile['profileInstalled'] else '打开 Apple 官方下载页，登录后取得 CFNetwork for iOS/iPadOS 文件，在下方选择并安装；手机若提示，请到设置 → 通用 → VPN 与设备管理确认。',None if profile['profileInstalled'] else 'profile')
            except Exception as ex:add('profile','检查诊断描述文件','unknown','未能读取：'+(str(ex) or type(ex).__name__),'profile')
            try:
                from pymobiledevice3.services.mobile_image_mounter import MobileImageMounterService,image_type_for_device
                async with MobileImageMounterService(ld) as svc:mounted=await asyncio.wait_for(svc.is_image_mounted(image_type_for_device(ld)),5)
                add('image','匹配开发者镜像','passed' if mounted else 'blocked','开发者镜像已挂载。' if mounted else '点击自动匹配并挂载，程序将下载所需镜像并连接选定手机。','mount' if not mounted else None)
            except Exception:add('image','检查开发者镜像','unknown','当前系统未返回镜像状态，可先连接开发者通道；若提示缺镜像，再点击自动匹配并挂载。','mount')
            mode=report['transport'];legacy=mode=='legacy-rsd'
            add('tunnel','开发者通道','pending',
                '启动时自动连接系统开发者服务。' if mode=='lockdown' else '使用你填写的已有隧道，并核对设备编号。' if mode=='manual-rsd' else
                '启动时自动建立进程内 USB 隧道，结束后自动关闭，无需手填 IP。' if mode=='userspace-usb' else
                '优先连接本机已有隧道；未找到时需要管理员权限和 Apple 网络驱动，程序将为选定手机建立隧道。')
    except Exception as ex:
        add('trust','解锁并信任电脑','blocked','连接未完成：'+discovery_error('ios',ex)+' 保持手机解锁后请求配对。','pair')
    return finish()

async def check_channel(p,root):
    from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
    async with await lockdown(p['device'],root) as ld:
        if not ld.paired:raise ValueError('请先在手机上信任电脑并完成配对')
        async with developer_provider(ld,p) as (provider,transport):
            async with DvtProvider(provider):
                return {'channelVerified':True,'transport':transport,'notice':'已连接并关闭测试通道；开始采集时会重新建立。尚未开始 HTTP 日志采集。'}
