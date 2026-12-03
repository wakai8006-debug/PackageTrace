"""Stable account references, scoped storage, and Windows-protected credentials.

The legacy registry key is immutable and retained for old evidence references.
New records use UUIDs; user-editable labels are never lookup keys.
"""
import asyncio
import base64
import copy
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
import uuid

import local_secrets
from . import telegram_mgr as tm

_locks_guard = threading.RLock()
_connections = {}
_vault_locks = {}


def lock_for(entry, table=_connections):
    from .process_lock import ProcessMutex, ProcessRLock
    aid = identity_id(entry)
    key = (str(Path(tm.WORK).resolve()), aid)
    with _locks_guard:
        path = Path(tm.WORK).resolve()/'locks'/('identity-' + aid + ('.connection' if table is _connections else '.vault'))
        return table.setdefault(key, ProcessMutex(path) if table is _connections else ProcessRLock(lambda: path))


def identity_id(entry):
    aid = str(entry.get('identity_id') or entry['account_id'])
    if tm._safe_component(aid) != aid: raise ValueError('身份编号无效')
    return aid


def identity_owner(entry):
    aid = identity_id(entry)
    if aid == entry['account_id']: return entry
    owner = lookup(aid)
    if identity_id(owner) != owner['account_id']: raise ValueError('身份关联不能多级跳转')
    expected = str(entry.get('telegram_user_id') or '')
    if not expected or expected != str(owner.get('telegram_user_id') or ''):
        raise ValueError('案件关联的 Telegram 身份不匹配')
    return owner


def related(entry):
    return [e for e in tm._registry().values() if identity_id(e) == identity_id(entry)]


def require_link(entry):
    current = lookup(entry['account_id'])
    if current.get('association_status') == 'unlinked':
        raise ValueError('此案件关联已解除，已下载资料仍可查看；请先恢复关联')


def lookup(ref):
    reg = tm._registry()
    matches = [e for key, e in reg.items() if isinstance(e, dict)
               and (str(e.get('account_id')) == str(ref) or key == ref)]
    if len(matches) != 1:
        raise ValueError('账号不存在或编号有歧义，请从账号中心重新选择')
    entry = copy.deepcopy(matches[0])
    if not entry.get('account_id'):
        raise ValueError('旧账号尚未完成编号迁移，请刷新账号中心')
    return entry


def root_for(entry):
    case = tm._case_registry().get(entry.get('case_id'))
    if not case:
        raise ValueError('账号所属案件不存在')
    case_root = Path(case['root']).resolve()
    expected = case_root / 'accounts' / tm._safe_component(entry['account_id'])
    root = Path(entry.get('account_root') or expected)
    # No account alias, junction or symlink may redirect into another account.
    historical = [Path(p)/'accounts'/entry['account_id'] for p in case.get('previous_roots', [])]
    if root.resolve() != expected.absolute() and root.absolute() not in historical and root.resolve() not in historical:
        raise ValueError('账号目录归属异常，已阻止访问')
    if expected.resolve() != expected.absolute(): raise ValueError('账号目录不能重定向')
    return expected


def owned_file(entry, path):
    root = root_for(entry)
    real = Path(path).resolve()
    if not real.is_relative_to(root.resolve()):
        # Historical flat dumps have a separate, exact legacy owner directory.
        legacy = (Path(tm.ACCOUNTS_DIR) / 'dumps' / tm._safe_component(entry['name'])).resolve()
        if not real.is_relative_to(legacy):
            raise ValueError('文件不属于当前账号')
    return real


def vault_path(entry):
    aid = identity_id(identity_owner(entry))
    if tm._safe_component(aid) != aid:
        raise ValueError('账号编号无效')
    root = Path(tm.WORK).resolve() / 'credentials'
    if root.resolve() != root:
        raise ValueError('凭据目录不能使用重定向目录')
    path = root / (aid + '.dpapi')
    if path.resolve() != path:
        raise ValueError('凭据文件不能使用重定向路径')
    return path


def read_vault(entry):
    try: value = local_secrets.read(vault_path(entry))
    except (OSError, ValueError) as exc:
        raise ValueError('无法解密此账号凭据，请使用原 Windows 用户或重新授权') from exc
    if value and value.get('account_id') != identity_id(entry):
        raise ValueError('登录凭据与账号编号不匹配')
    return value


def write_vault(entry, **patch):
    with lock_for(entry, _vault_locks):
        value = read_vault(entry)
        value.update(patch, account_id=identity_id(entry), schema_version=1)
        path = vault_path(entry)
        path.parent.mkdir(parents=True, exist_ok=True)
        local_secrets.write(path, value)
        if read_vault(entry) != value:
            raise ValueError('凭据加密校验失败')
        return value


def credential_config(entry):
    value = read_vault(entry)
    if 'connection' not in value:
        api_id, api_hash = tm._creds()
        env = entry.get('login_environment') or {}
        value = write_vault(entry, connection={
            'api_id': api_id, 'api_hash': api_hash,
            'proxy_url': env.get('proxy_url', os.environ.get('TG_PROXY', '')),
        })
    if entry.get('login_environment', {}).get('proxy_url') is not None:
        entry['login_environment'].pop('proxy_url', None)
        tm._update_account(entry['name'], entry)
    return value['connection']


def read_legacy_session(entry):
    path = owned_file(entry, root_for(entry) / 'private' / 'account.session')
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        row = db.execute('SELECT dc_id, server_address, port, auth_key FROM sessions LIMIT 1').fetchone()
    if not row or not row[3]:
        return {}
    return {'dc_id': row[0], 'server_address': row[1], 'port': row[2],
            'auth_key': base64.b64encode(row[3]).decode('ascii')}


def authorization(entry):
    owner = identity_owner(entry)
    value = read_vault(entry)
    if owner.get('status') == 'revoked' or entry.get('association_status') == 'unlinked':
        return {}
    return value.get('authorization') or read_legacy_session(owner)


def make_session(entry, *, readonly=False):
    from telethon.sessions import MemorySession
    from telethon.crypto import AuthKey
    payload = authorization(entry)

    class ProtectedSession(MemorySession):
        def save(self):
            if self.auth_key and self.auth_key.key:
                auth = {'dc_id': self.dc_id, 'server_address': self.server_address,
                        'port': self.port, 'auth_key': base64.b64encode(self.auth_key.key).decode('ascii')}
                if read_vault(entry).get('authorization') != auth:
                    write_vault(entry, authorization=auth)
        def delete(self):
            write_vault(entry, authorization={})
    session = MemorySession() if readonly else ProtectedSession()
    if payload:
        session.set_dc(payload['dc_id'], payload['server_address'], payload['port'])
        session.auth_key = AuthKey(base64.b64decode(payload['auth_key']))
    return session


def migrate_credentials(entry):
    """Verify the encrypted replacement before removing working plaintext sessions.

    Original imported evidence under intake is intentionally retained.
    """
    if identity_id(entry) != entry['account_id']: return bool(authorization(entry))
    credential_config(entry)
    auth = authorization(entry)
    if auth:
        write_vault(entry, authorization=auth)
        for path in session_files(entry):
            if path.is_file():
                path.unlink()
    return bool(auth)


def session_files(entry):
    root = root_for(entry)
    candidates = [root/'private/account.session',
                  (Path(tm.ACCOUNTS_DIR)/f"{tm._safe_component(entry['name'])}.session").resolve()]
    for field in ('legacy_session', 'session'):
        raw = entry.get(field)
        if not raw:
            continue
        path = Path(raw)
        if not path.is_absolute(): path = Path(tm.ACCOUNTS_DIR)/path
        real = path.resolve()
        legacy = (Path(tm.ACCOUNTS_DIR)/f"{tm._safe_component(entry['name'])}.session").resolve()
        if real not in (legacy, (root/'private/account.session').resolve()):
            raise ValueError('历史凭据路径归属异常')
        candidates.append(real)
    result = set()
    for path in candidates:
        for suffix in ('', '-journal', '-wal', '-shm'):
            p = Path(str(path)+suffix)
            if p.resolve() != p.absolute(): raise ValueError('凭据文件不能重定向')
            result.add(p)
    return result


def bind_identity(entry, me, *, persist=True):
    actual = str(getattr(me, 'id', '') or '')
    if not actual: raise ValueError('无法核验 Telegram 用户 ID')
    with tm._REGISTRY_LOCK:
        current = lookup(entry['account_id'])
        require_link(current)
        expected = str(current.get('telegram_user_id') or (current.get('meta') or {}).get('id') or '')
        if expected and expected != actual:
            raise ValueError('登录身份与原账号不一致，已阻止读取和写入；请为新身份建立账号档案')
        for other in tm._registry().values():
            if identity_id(other) == identity_id(entry): continue
            other_id = str(other.get('telegram_user_id') or (other.get('meta') or {}).get('id') or '')
            if actual == other_id:
                raise ValueError('此 Telegram 身份已登记，请在账号中心使用已有档案的「关联其他案件」')
        entry.update(telegram_user_id=actual, verified=True, status='active', credential_error='')
        if persist and (not current.get('telegram_user_id') or not current.get('verified') or current.get('status') == 'revoked'):
            current.update(telegram_user_id=actual, verified=True, status='active', credential_error='', updated_at=tm._now())
            tm._update_account(current['name'], current)
        return me


def public_account(entry):
    result = copy.deepcopy(entry)
    source = next((e for e in tm._registry().values() if e.get('account_id') == entry['account_id']), entry)
    owner = identity_owner(source)
    result['identity_id'] = identity_id(source)
    result['credential_owner_id'] = owner['account_id']
    result['association_status'] = source.get('association_status', 'linked')
    result['linked_cases'] = [{'account_id':e['account_id'], 'case_id':e['case_id'],
                             'title':tm._case_registry().get(e['case_id'],{}).get('title',e['case_id']),
                             'status':e.get('association_status','linked')} for e in related(source)]
    result['status'] = owner.get('status', 'active')
    result['verified'] = owner.get('verified', False)
    result['display_name'] = entry.get('display_name') or entry.get('meta', {}).get('name') or entry['name']
    result['name'] = entry['account_id']
    result['reference_key'] = entry.get('reference_key') or entry['name']
    result['telegram_user_id'] = str(entry.get('telegram_user_id') or entry.get('meta', {}).get('id') or '')
    phone = str(entry.get('phone') or entry.get('meta', {}).get('phone') or '')
    result['masked_phone'] = phone[:3] + '…' + phone[-4:] if len(phone)>7 else ('已记录' if phone else '')
    for key in ('phone_code_hash', 'session', 'legacy_session', 'session_migrated_from', 'intake', 'intakes'):
        result.pop(key, None)
    env = result.get('login_environment', {})
    env.pop('proxy_url', None)
    result['credential_storage'] = 'not_applicable_offline' if source.get('source') == 'official_export' else 'windows_dpapi' if vault_path(source).exists() else 'pending_migration'
    return result


def create_account(case_id, display_name):
    label = str(display_name or '').strip()
    if not label or len(label)>80: raise ValueError('账号备注需为 1–80 个字符')
    if case_id not in tm._case_registry(): raise ValueError('请先选择或创建案件')
    aid = uuid.uuid4().hex
    with tm._REGISTRY_LOCK:
        entry = tm._default_account_entry(aid, case_id=case_id)
        entry.update(display_name=label)
        entry['name'] = entry['account_id']
        tm._update_account(entry['name'], entry)
    credential_config(entry)
    return public_account(tm._account_summary(entry))


def rename(ref, label):
    label = str(label or '').strip()
    if not label or len(label)>80: raise ValueError('账号备注需为 1–80 个字符')
    with tm._REGISTRY_LOCK:
        entry = lookup(ref)
        previous = entry.get('display_name') or entry['name']
        entry.update(display_name=label, display_revision=entry.get('display_revision', 0)+1, updated_at=tm._now())
        tm._update_account(entry['name'], entry)
        record_event(entry, 'renamed', previous=previous, display_name=label)
    return public_account(tm._account_summary(entry))


def associate(ref, case_id):
    with tm._REGISTRY_LOCK:
        owner = identity_owner(lookup(ref))
        if not owner.get('verified') or not owner.get('telegram_user_id') or owner.get('status')=='revoked' or not read_vault(owner).get('authorization'):
            raise ValueError('请先核验原账号身份并保留有效授权，再关联其他案件')
        if case_id not in tm._case_registry(): raise ValueError('目标案件不存在')
        existing = next((e for e in related(owner) if e['case_id'] == case_id), None)
        if existing:
            if existing.get('association_status') == 'unlinked': return set_association(existing['account_id'], True)
            return public_account(tm._account_summary(existing))
        entry = tm._default_account_entry(uuid.uuid4().hex, case_id=case_id)
        entry.update(name=entry['account_id'], identity_id=owner['account_id'], association_status='linked',
                     display_name=owner.get('display_name') or owner['name'], telegram_user_id=owner['telegram_user_id'],
                     verified=True, status=owner.get('status','active'), login_environment=copy.deepcopy(owner.get('login_environment',{})))
        tm._update_account(entry['name'], entry)
        record_event(entry, 'case_associated', identity_id=owner['account_id'], source_case_id=owner['case_id'])
        return public_account(tm._account_summary(entry))


def set_association(ref, linked):
    with tm._REGISTRY_LOCK:
        entry = lookup(ref)
        entry.update(association_status='linked' if linked else 'unlinked', association_revision=entry.get('association_revision',0)+1, updated_at=tm._now())
        tm._update_account(entry['name'], entry)
        record_event(entry, 'case_link_restored' if linked else 'case_unlinked', archives_preserved=True)
        return public_account(tm._account_summary(entry))


def remove_credentials(ref):
    entry = identity_owner(lookup(ref))
    gate = lock_for(entry)
    if not gate.acquire(False): raise ValueError('此账号正在连接，请先停止任务或等待授权结束')
    try:
        links = related(entry)
        if any(tm._active_job_for_account(e['account_id']) for e in links): raise ValueError('请先停止此身份在所有案件中的采集任务')
        for item in links:
            for path in session_files(item):
                if path.is_file(): path.unlink()
        path = vault_path(entry)
        if path.exists(): path.unlink()
        with tm._REGISTRY_LOCK:
            for item in links:
                item = lookup(item['account_id'])
                item.update(status='revoked', verified=False, revoked_at=tm._now(), updated_at=tm._now())
                for key in ('phone_code_hash', 'legacy_session', 'session_migrated_from'): item.pop(key, None)
                tm._update_account(item['name'], item)
                record_event(item, 'local_credentials_removed', archives_preserved=True, identity_id=identity_id(entry))
        return {'removed': True, 'deleted': True, 'account_id': entry['account_id'], 'archives_preserved': True,
                'message': '本机登录凭据已移除，已下载资料保留；未向 Telegram 发出远程注销请求'}
    finally: gate.release()


def record_event(entry, event, **details):
    # Administrative audit is separate from immutable acquisition batches.
    with tm._REGISTRY_LOCK:
        path = owned_file(entry, root_for(entry)/'state/account-events.jsonl')
        path.parent.mkdir(parents=True, exist_ok=True)
        row = {'at': tm._now(), 'case_id': entry['case_id'], 'account_id': entry['account_id'],
               'event': event, **details}
        with path.open('a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False)+'\n'); f.flush(); os.fsync(f.fileno())


def client_class():
    from telethon import TelegramClient
    class IsolatedClient(TelegramClient):
        async def connect(self):
            if getattr(self, '_account_lease', False): return await super().connect()
            from .task_scheduler import owns
            if owns(self._account_entry):
                try:
                    require_link(self._account_entry)
                    await super().connect()
                    if await self.is_user_authorized(): bind_identity(self._account_entry, await self.get_me())
                    return
                except BaseException:
                    await self.disconnect()
                    raise
            gate = lock_for(self._account_entry)
            deadline = time.monotonic()+20
            while not gate.acquire(False):
                if time.monotonic()>deadline: raise ValueError('此账号正在执行连接任务，请稍后重试')
                await asyncio.sleep(.1)
            self._account_lease = True
            try:
                require_link(self._account_entry)
                if identity_owner(lookup(self._account_entry['account_id'])).get('status') == 'revoked':
                    raise ValueError('登录凭据已移除，请重新授权')
                await super().connect()
                if await self.is_user_authorized():
                    bind_identity(self._account_entry, await self.get_me())
            except BaseException:
                await self.disconnect()
                raise
        async def _disconnect_coro(self):
            try:
                await super()._disconnect_coro()
            finally:
                if getattr(self, '_account_lease', False):
                    self._account_lease = False
                    lock_for(self._account_entry).release()
    return IsolatedClient
