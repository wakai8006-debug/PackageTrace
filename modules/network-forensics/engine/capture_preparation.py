"""Prepare the selected phone from the capture action, retaining every mutation audit.

Apple's CFNetwork download currently requires authentication. A file explicitly
imported by the operator is reusable; HTML or unrelated payloads are never sent
to a phone as if they were a diagnostic profile.
"""
import asyncio
import hashlib
import plistlib
import re
from pathlib import Path
from devices import device_operation
from ios_setup import inspect_setup
from storage import atomic_json, utc


def profile_document(data):
    if not data or len(data) > 2 * 1024 * 1024:
        raise ValueError('CFNetwork 描述文件必须小于 2 MiB')
    try:
        document = plistlib.loads(data)
    except Exception:
        # Parse signed CMS only to inspect its payload. This is not signature
        # verification; the bytes sent to iOS remain completely unchanged.
        from pyasn1.codec.der.decoder import decode
        from pyasn1.type import univ, namedtype, tag
        try:
            explicit = tag.Tag(tag.tagClassContext, tag.tagFormatConstructed, 0)
            class ContentInfo(univ.Sequence):
                componentType = namedtype.NamedTypes(namedtype.NamedType('type', univ.ObjectIdentifier()), namedtype.NamedType('content', univ.Any().subtype(explicitTag=explicit)))
            class Encapsulated(univ.Sequence):
                componentType = namedtype.NamedTypes(namedtype.NamedType('type', univ.ObjectIdentifier()), namedtype.NamedType('content', univ.OctetString().subtype(explicitTag=explicit)))
            class SignedData(univ.Sequence):
                componentType = namedtype.NamedTypes(namedtype.NamedType('version', univ.Integer()), namedtype.NamedType('algorithms', univ.SetOf(componentType=univ.Any())), namedtype.NamedType('encapsulated', Encapsulated()), namedtype.OptionalNamedType('certificates', univ.SetOf(componentType=univ.Any()).subtype(implicitTag=explicit)), namedtype.OptionalNamedType('crls', univ.SetOf(componentType=univ.Any()).subtype(implicitTag=tag.Tag(tag.tagClassContext, tag.tagFormatConstructed, 1))), namedtype.NamedType('signers', univ.SetOf(componentType=univ.Any())))
            value, rest = decode(data, asn1Spec=ContentInfo())
            if rest or str(value['type']) != '1.2.840.113549.1.7.2': raise ValueError()
            signed, rest = decode(bytes(value['content']), asn1Spec=SignedData())
            if rest or str(signed['encapsulated']['type']) != '1.2.840.113549.1.7.1': raise ValueError()
            document = plistlib.loads(bytes(signed['encapsulated']['content']))
        except Exception as ex:
            raise ValueError('文件不是有效描述文件；请勿导入登录页或下载网页') from ex
    identity = str(document.get('PayloadIdentifier', '')) + ' ' + str(document.get('PayloadDisplayName', '')) if isinstance(document, dict) else ''
    if not isinstance(document, dict) or document.get('PayloadType') != 'Configuration' or 'cfnetwork' not in identity.lower():
        raise ValueError('请选择 CFNetwork Diagnostics 描述文件')
    payloads = document.get('PayloadContent')
    if not isinstance(payloads, list) or not payloads or not all(isinstance(p, dict) for p in payloads):
        raise ValueError('CFNetwork 描述文件缺少配置内容')
    prohibited = ('security.', 'mdm', 'vpn', 'proxy', 'wifi', 'webcontent-filter')
    if any(any(word in str(p.get('PayloadType', '')).lower() for word in prohibited) for p in payloads):
        raise ValueError('此文件还包含证书、设备管理或网络配置，不能作为诊断文件自动安装')
    return document


def cache_profile(root, upload):
    if not re.fullmatch(r'[a-f0-9]{32}', str(upload)): raise ValueError('请先选择描述文件')
    path = Path(root) / 'uploads' / upload
    if path.stat().st_size > 2 * 1024 * 1024: raise ValueError('CFNetwork 描述文件必须小于 2 MiB')
    data = path.read_bytes()
    doc = profile_document(data)
    digest = hashlib.sha256(data).hexdigest()
    folder = Path(root) / 'profiles'; folder.mkdir(exist_ok=True)
    # Content address prevents readers seeing a partly replaced selected file.
    path = folder / (digest + '.mobileconfig')
    if not path.exists():
        temporary = folder / (digest + '.tmp'); temporary.write_bytes(data); temporary.replace(path)
    meta = {'sha256': digest, 'identifier': doc.get('PayloadIdentifier'), 'name': doc.get('PayloadDisplayName'),
            'source': 'operator-provided', 'signatureVerified': False, 'importedAt': utc()}
    atomic_json(folder / 'cfnetwork.json', meta)
    return meta


def cached_upload(root):
    import json
    import uuid
    folder = Path(root) / 'profiles'; meta_path = folder / 'cfnetwork.json'
    if not meta_path.exists(): return None
    meta = json.loads(meta_path.read_text('utf-8')); digest = str(meta.get('sha256', ''))
    if not re.fullmatch(r'[a-f0-9]{64}', digest): raise ValueError('诊断文件缓存索引无效，请重新导入')
    data = (folder / (digest + '.mobileconfig')).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest: raise ValueError('诊断文件缓存校验失败，请重新导入')
    profile_document(data)
    key = uuid.uuid4().hex; uploads = Path(root) / 'uploads'; uploads.mkdir(exist_ok=True)
    (uploads / key).write_bytes(data)
    return key, meta


async def prepare_capture(payload, root):
    device = str(payload.get('device', '')); kind = payload.get('kind')
    if not device or payload.get('confirmation') != device: raise ValueError('请先选择采集设备')
    if kind not in ('pcap', 'diagnostics', 'inspector'): raise ValueError('此方式无需 iPhone 准备')
    performed = []
    for _ in range(6):
        report = await inspect_setup(payload, root)
        report['operations'] = performed
        if report['ready']: return report
        next_id = report.get('next')
        step = next((c for c in report['checks'] if c['id'] == next_id), {})
        action = step.get('action')
        if action not in ('pair', 'profile', 'mount', 'developer-reveal') or action in [x['action'] for x in performed]:
            return report
        call = dict(payload, operation=action)
        imported = None
        if action == 'profile':
            imported = cached_upload(root)
            if imported is None:
                step['message'] = '首次需要导入 CFNetwork Diagnostics 文件；导入一次后，其他设备可直接复用并通过 USB 安装。已装过的手机会自动跳过。'
                return report
            call.update(operation='profile-install', upload=imported[0])
        try:
            result = await device_operation(call, root)
        finally:
            if imported: (Path(root) / 'uploads' / imported[0]).unlink(missing_ok=True)
        performed.append({'action': action, 'id': result['id'], 'sha256': imported[1]['sha256'] if imported else None})
        # Never repeatedly submit installation or reboot a phone while waiting
        # for its owner to approve a system prompt.
        if action in ('profile', 'developer-reveal'):
            report = await inspect_setup(payload, root); report['operations'] = performed
            if report['ready']: return report
            if report.get('next') == next_id: return report
    return report
