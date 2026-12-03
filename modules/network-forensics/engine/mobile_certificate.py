"""Deliver only this workspace's public CA to the explicitly selected phone."""
import asyncio
import hashlib
import plistlib
import re
import struct
import time
import uuid
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
import authority
from devices import adb_devices, adb_read, adb_socket, exact, lockdown
from storage import atomic_json, utc


def certificate_material(root):
    cert = x509.load_pem_x509_certificate(authority.ensure(root).read_bytes())
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    identifier = 'io.packagetrace.capture.ca.' + fingerprint
    profile_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, identifier))
    name = 'PackageTrace CA ' + fingerprint[:12]
    der = cert.public_bytes(serialization.Encoding.DER)
    common = {'PayloadVersion': 1, 'PayloadOrganization': 'PackageTrace'}
    profile = dict(common, PayloadType='Configuration', PayloadIdentifier=identifier,
                   PayloadUUID=profile_uuid, PayloadDisplayName=name,
                   PayloadDescription='包迹 HTTPS 采集证书。仅包含本工作空间公有证书。',
                   PayloadRemovalDisallowed=False, PayloadContent=[dict(
                       common, PayloadType='com.apple.security.root', PayloadIdentifier=identifier+'.root',
                       PayloadUUID=str(uuid.uuid5(uuid.NAMESPACE_URL, identifier+'.root')),
                       PayloadDisplayName=name, PayloadCertificateFileName=name+'.cer', PayloadContent=der)])
    return {'subject': cert.subject.rfc4514_string(), 'sha256': fingerprint, 'name': name,
            'profileIdentifier': identifier, 'profileUuid': profile_uuid,
            'phonePath': '/sdcard/Download/PackageTrace-CA-'+fingerprint[:12]+'.cer'}, der, plistlib.dumps(profile)


def profile_present(response, meta):
    profiles = response.get('ProfileMetadata', {})
    if not isinstance(profiles, dict):
        raise ValueError('手机返回的描述文件列表格式异常')
    current = profiles.get(meta['profileIdentifier'])
    if current is None:
        return False
    if str(current.get('PayloadUUID', '')).lower() != meta['profileUuid'].lower():
        raise ValueError('手机中有同名但标识不匹配的描述文件，未覆盖；请先核对设备工具中的描述文件信息。')
    return True


def adb_push_certificate(device, path, data):
    # ADB SYNC writes a fixed, fingerprint-scoped path. No arbitrary phone path or shell input.
    if not re.fullmatch(r'/sdcard/Download/PackageTrace-CA-[a-f0-9]{12}\.cer', path) or len(data) > 65536:
        raise ValueError('证书传输参数无效')
    with adb_socket(device, 'sync:') as sock:
        sock.settimeout(8)
        target = (path+',33188').encode()  # regular file, 0644
        sock.sendall(b'SEND'+struct.pack('<I', len(target))+target)
        sock.sendall(b'DATA'+struct.pack('<I', len(data))+data)
        sock.sendall(b'DONE'+struct.pack('<I', int(time.time())))
        kind, length = struct.unpack('<4sI', exact(sock, 8))
        if kind != b'OKAY':
            message = exact(sock, min(length, 4096)).decode(errors='replace') if kind == b'FAIL' else '未知响应'
            raise ValueError('手机未接收证书：'+message)


def adb_read_certificate(device, path):
    if not re.fullmatch(r'/sdcard/Download/PackageTrace-CA-[a-f0-9]{12}\.cer', path):
        raise ValueError('证书路径无效')
    with adb_socket(device, 'sync:') as sock:
        sock.settimeout(8)
        target = path.encode(); sock.sendall(b'RECV'+struct.pack('<I', len(target))+target)
        chunks = []; size = 0
        while True:
            kind, length = struct.unpack('<4sI', exact(sock, 8))
            if kind == b'DONE':
                return b''.join(chunks)
            if kind == b'FAIL':
                raise ValueError('手机证书文件暂不可读：'+exact(sock, min(length, 4096)).decode(errors='replace'))
            size += length
            if kind != b'DATA' or size > 65536:
                raise ValueError('手机证书文件响应异常')
            chunks.append(exact(sock, length))


def android_certificate(p, meta, der, update):
    device = p['device']
    match = next((d for d in adb_devices() if d['id'] == device), None)
    if match is None:
        raise ValueError('所选手机已断开，请重新连接后重试')
    if match['state'] != 'device':
        return {'state': 'needs_authorization', 'installed': None, 'trustVerified': False,
                'message': '解锁手机并允许 USB 调试，再点击重新检查。'}
    result = {'installed': None, 'trustVerified': False, 'name': match['name']}
    if p['action'] == 'status':
        try:
            transferred = adb_read_certificate(device, meta['phonePath']) == der
        except (OSError, ValueError):
            transferred = False
        return dict(result, state='awaiting_phone' if transferred else 'ready_to_deliver',
                    transferred=transferred,
                    message=('证书已在手机 Download 文件夹；安装与信任状态需在手机核对。' if transferred
                             else '点击“一键准备证书”，电脑会传送证书并打开手机安装相关页面。'))
    update('transferring')
    adb_push_certificate(device, meta['phonePath'], der)
    if adb_read_certificate(device, meta['phonePath']) != der:
        raise ValueError('手机上的证书与本工作空间不一致，已停止；请重新传送')
    update('transferred')
    # Android 11+ requires CA installation via Settings. Do not claim a launch installs/trusts it.
    try:
        sdk = int(adb_read(device, 'shell:getprop ro.build.version.sdk').strip())
    except (ValueError, OSError):
        sdk = 30
    commands = []
    if sdk < 30:
        commands.append('shell:am start -a android.intent.action.VIEW -d file://'+meta['phonePath']+' -t application/x-x509-ca-cert')
    commands.append('shell:am start -a android.settings.SECURITY_SETTINGS')
    opened = False
    for command in commands:
        try:
            response = adb_read(device, command).decode(errors='replace')
            if re.search(r'error|exception|denial|not found|unable', response, re.I):
                continue
            opened = 'Starting:' in response or 'brought to the front' in response
            if opened: break
        except OSError:
            continue
    return dict(result, state='awaiting_phone', transferred=True, settingsOpened=opened, sdk=sdk,
                message=('证书已传送并校验。'+('已请求打开手机安装相关页面。' if opened else '请打开手机安全设置。')+
                         '在“安装证书 → CA 证书”中选择 Download 内的 '+Path(meta['phonePath']).name+'，按手机提示确认。'))


async def mobile_certificate(p, root):
    action = p.get('action', 'status'); platform = p.get('platform'); device = str(p.get('device', ''))
    if action not in ('status', 'install') or platform not in ('ios', 'android'):
        raise ValueError('请选择支持的手机和证书操作')
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', device):
        raise ValueError('请选择具体手机')
    if action == 'install' and p.get('confirmation') != device:
        raise ValueError('请通过所选手机的“一键准备证书”按钮提交')
    p = dict(p, action=action, device=device)
    meta, der, profile = certificate_material(root)
    report = dict(meta, id=uuid.uuid4().hex, device=device, platform=platform,
                  action=action, startedAt=utc(), state='checking', trustVerified=False)
    folder = Path(root)/'device-operations'/report['id']
    if action == 'install': folder.mkdir(parents=True)
    def update(state, **values):
        report.update(state=state, **values)
        if action == 'install': atomic_json(folder/'operation.json', report)
    update('checking')
    try:
        if platform == 'android':
            result = await asyncio.to_thread(android_certificate, p, meta, der, update)
        else:
            from pymobiledevice3.services.mobile_config import MobileConfigService
            update('connecting')
            async with await lockdown(device, root, pair=action == 'install') as ld:
                if not ld.paired:
                    result = {'state': 'needs_authorization', 'installed': False,
                              'message': '点击“一键准备证书”，解锁手机并信任电脑；配对后自动下发证书。'}
                else:
                    async with MobileConfigService(ld) as svc:
                        installed = profile_present(await svc.get_profile_list(), meta)
                        submitted = False
                        if action == 'install' and not installed:
                            update('submitting', installed=False)
                            await svc.install_profile(profile); submitted = True
                            update('submitted', submitted=True)
                            try: installed = profile_present(await svc.get_profile_list(), meta)
                            except Exception: installed = None
                        result = {'state': 'profile_installed' if installed else 'awaiting_phone' if submitted else 'ready_to_deliver',
                                  'installed': installed, 'submitted': submitted,
                                  'message': ('已在手机描述文件列表确认本工作空间证书。请核对“通用 → 关于本机 → 证书信任设置”中的完全信任。' if installed
                                              else '已向手机提交证书。在“设置 → 通用 → VPN 与设备管理”完成安装，再检查证书信任设置。' if submitted
                                              else '已连接手机。点击“一键准备证书”，直接通过 USB 下发，无需导出文件。')}
        update(result.pop('state'), **result, checkedAt=utc())
        return report
    except BaseException as ex:
        update('failed', error=str(ex), completedAt=utc())
        raise
