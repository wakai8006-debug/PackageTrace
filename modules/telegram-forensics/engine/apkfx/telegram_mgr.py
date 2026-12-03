"""Telegram 多账号取证管理与封存。

主目标:
- 每个账号独立空间,避免账号、会话、取证批次互相串味
- 每次提取形成独立 acquisition,带 request / progress / result / media / manifest
- 支持字段选择、进度回传、取消,并保持对旧 API 的兼容

说明:
- 这里只负责证据采集、封存和数据整形,不做 UI
- 外部入口使用固定 account_id，保留旧注册键以读取历史证据
"""
from __future__ import annotations

import asyncio
import base64
import copy
import glob
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from functools import wraps
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from apkfx.evidence_signing import sign_file


DC_IP = {
    1: ("149.154.175.53", 443),
    2: ("149.154.167.51", 443),
    3: ("149.154.175.100", 443),
    4: ("149.154.167.91", 443),
    5: ("91.108.56.130", 443),
}

_DEF_API_ID = 0
_DEF_API_HASH = ""

WORK = os.environ.get("PACKAGETRACE_TG_DATA", "work")
ACCOUNTS_DIR = os.path.join(WORK, "tg_accounts")
_REGISTRY_PATH = os.path.join(ACCOUNTS_DIR, "registry.json")
_CASES_PATH = os.path.join(ACCOUNTS_DIR, "cases.json")
_JOB_DIR = os.path.join(ACCOUNTS_DIR, "state", "jobs")
_JOB_LOCK = threading.RLock()
_JOBS: dict[str, dict[str, Any]] = {}
from .process_lock import ProcessRLock
_PHONE_LOGIN_LOCK = ProcessRLock(lambda: Path(WORK)/'locks'/'phone-login.lock')
_REGISTRY_LOCK = ProcessRLock(lambda: Path(WORK)/'locks'/'registry.lock')


def _registry_transaction(fn):
    @wraps(fn)
    def guarded(*args, **kwargs):
        with _REGISTRY_LOCK:
            return fn(*args, **kwargs)
    return guarded

_DIALOG_TYPE_LABELS: dict[str, str] = {
    "private_contact": "私聊 / 联系人",
    "private_non_contact": "私聊 / 非联系人",
    "bot": "私聊 / Bot",
    "private_flagged": "私聊 / 已注销或受限可疑",
    "group_basic": "群组 / 普通群",
    "group_super": "群组 / 超级群",
    "group_forum": "群组 / 论坛群",
    "channel_public": "频道 / 公开频道",
    "channel_private": "频道 / 私有频道",
    "linked_discussion": "频道 / 关联讨论区",
    "saved_messages": "收藏夹",
    "service_notifications": "服务通知",
    "secret_chat": "秘密聊天线索",
}
_ALLOWED_DIALOG_TYPES = set(_DIALOG_TYPE_LABELS)


def _creds():
    return (
        int(os.environ.get("TG_API_ID", _DEF_API_ID)),
        os.environ.get("TG_API_HASH", _DEF_API_HASH),
    )


def _login_rate_path() -> str:
    return os.path.join(ACCOUNTS_DIR, "state", "phone_login_rate.json")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def _parse_epoch(value: Any) -> float:
    if not value:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    raw = str(value)
    for parser in (
        lambda x: datetime.strptime(x, "%Y-%m-%dT%H:%M:%S%z"),
        lambda x: datetime.fromisoformat(x.replace("Z", "+00:00")),
    ):
        try:
            return parser(raw).timestamp()
        except Exception:
            continue
    return 0.0


def _stable_int(seed: str) -> int:
    return int(hashlib.sha256(str(seed).encode("utf-8", "replace")).hexdigest()[:8], 16)


_TG_DEVICE_MODELS = [
    "APK_FX Field Station",
    "APK_FX Evidence Node",
    "APK_FX Lab Workstation",
    "APK_FX Case Terminal",
    "APK_FX Forensic Console",
]


def _account_login_environment(entry: dict[str, Any]) -> dict[str, Any]:
    """Return and persist the per-account Telegram login environment.

    This is engineering isolation, not a promise to bypass Telegram risk
    controls.  Each account keeps a stable session path and stable client
    metadata so multiple accounts are not all presented as the exact same
    new login client.
    """
    env = entry.get("login_environment")
    if not isinstance(env, dict):
        env = {}
    account_id = _safe_component(entry.get("account_id") or entry.get("name") or uuid.uuid4().hex)
    idx = _stable_int(account_id)
    api_id, api_hash = _creds()
    env.setdefault("schema_version", 1)
    env.setdefault("environment_id", hashlib.sha256(f"{account_id}:{api_id}".encode()).hexdigest()[:16])
    env.setdefault("api_id", api_id)
    env.setdefault("api_hash_sha256", hashlib.sha256(str(api_hash).encode()).hexdigest())
    env.setdefault("device_model", os.environ.get("TG_DEVICE_MODEL") or f"{_TG_DEVICE_MODELS[idx % len(_TG_DEVICE_MODELS)]} {account_id[:6]}")
    env.setdefault("system_version", os.environ.get("TG_SYSTEM_VERSION") or f"Windows local/{account_id[:8]}")
    env.setdefault("app_version", os.environ.get("TG_APP_VERSION") or "PackageTrace-TG/0.4.0")
    env.setdefault("lang_code", os.environ.get("TG_LANG_CODE", "en"))
    env.setdefault("system_lang_code", os.environ.get("TG_SYSTEM_LANG_CODE", "en-US"))
    env.setdefault("created_at", _now())
    env.setdefault("updated_at", _now())
    entry["login_environment"] = env
    return env


def _telethon_proxy_from_env(env: dict[str, Any]) -> Any:
    """Best-effort Telethon proxy tuple from TG_PROXY.

    If PySocks is not installed or the URL is unsupported, we record the URL
    in account metadata but do not fail all local/non-proxy deployments.
    """
    proxy_url = str(env.get("proxy_url") or "").strip()
    if not proxy_url:
        return None
    try:
        import socks  # type: ignore
        from urllib.parse import urlparse
    except Exception:
        raise ValueError('代理支持组件不可用，已停止连接')
    parsed = urlparse(proxy_url)
    scheme = parsed.scheme.lower()
    proxy_type = {
        "socks5": socks.SOCKS5,
        "socks4": socks.SOCKS4,
        "http": socks.HTTP,
        "https": socks.HTTP,
    }.get(scheme)
    if not proxy_type or not parsed.hostname or not parsed.port:
        raise ValueError('账号代理配置无效，已停止连接')
    return (proxy_type, parsed.hostname, parsed.port, True, parsed.username, parsed.password)


def _telethon_client(entry: dict[str, Any], *, session=None):
    if entry.get('source') == 'official_export':
        raise ValueError('这是官方导出的离线资料，无登录凭据；请在本地分析中查看，联网采集需另建账号档案')
    scope=os.environ.get('PACKAGETRACE_TG_ACCOUNT_ID')
    if scope and entry.get('account_id')!=scope: raise ValueError('连接身份不属于此账号进程')
    from . import account_isolation as isolation
    isolation.require_link(entry)
    config = isolation.credential_config(entry)
    api_id, api_hash = config['api_id'], config['api_hash']
    if not isinstance(api_id, int) or api_id <= 0 or not re.fullmatch(r'[a-fA-F0-9]{32}', str(api_hash)):
        raise ValueError('联网功能需要自己的 Telegram API ID 和 API Hash，请先在连接设置中配置；官方导出资料可直接离线导入')
    env = _account_login_environment(entry)
    kwargs: dict[str, Any] = {
        "device_model": env.get("device_model"),
        "system_version": env.get("system_version"),
        "app_version": env.get("app_version"),
        "lang_code": env.get("lang_code") or "en",
        "system_lang_code": env.get("system_lang_code") or "en-US",
    }
    proxy = _telethon_proxy_from_env(config)
    if proxy:
        kwargs["proxy"] = proxy
    client = isolation.client_class()(session if session is not None else isolation.make_session(entry), api_id, api_hash, **kwargs)
    client._account_entry = entry
    return client


def _phone_login_rate_state() -> dict[str, Any]:
    data = _read_json(_login_rate_path(), {})
    return data if isinstance(data, dict) else {}


def _save_phone_login_rate_state(data: dict[str, Any]) -> None:
    _write_json_atomic(_login_rate_path(), data)


def _record_phone_login_event(account: str, phone: str, event: str, error_code: str = "") -> None:
    if os.environ.get("TG_PHONE_LOGIN_DISABLE_RATE_LIMIT") == "1":
        return
    with _PHONE_LOGIN_LOCK:
        now = time.time()
        state = _phone_login_rate_state()
        events = [x for x in (state.get("events") or []) if isinstance(x, dict) and now - float(x.get("ts", 0) or 0) < 3600]
        row = {"ts": now, "at": _now(), "account": account, "phone_sha256": hashlib.sha256(phone.encode()).hexdigest(), "event": event}
        if error_code:
            row["error_code"] = error_code
        events.append(row)
        state["events"] = events[-200:]
        state["last_attempt_ts"] = now
        state["last_attempt_at"] = row["at"]
        hard_errors = [x for x in events if x.get("event") == "failure" and x.get("error_code") in {"send_code_unavailable", "phone_number_flood", "flood_wait"}]
        threshold = _env_int("TG_PHONE_LOGIN_ENV_FAILURE_THRESHOLD", 2)
        if len(hard_errors) >= threshold:
            cooldown = _env_int("TG_PHONE_LOGIN_ENV_COOLDOWN_SECONDS", 1800)
            state["environment_block_until_ts"] = max(float(state.get("environment_block_until_ts") or 0), now + cooldown)
            state["environment_block_reason"] = "多个账号/手机号在同一环境连续触发 Telegram 发码限制"
            state["environment_block_at"] = _now()
        _save_phone_login_rate_state(state)


def _phone_login_guard(entry: dict[str, Any], phone: str) -> dict[str, Any] | None:
    if os.environ.get("TG_PHONE_LOGIN_DISABLE_RATE_LIMIT") == "1":
        return None
    now = time.time()
    with _PHONE_LOGIN_LOCK:
        state = _phone_login_rate_state()
        block_until = float(state.get("environment_block_until_ts") or 0)
        if block_until > now:
            retry = max(1, int(block_until - now))
            return {
                "code": "environment_cooldown",
                "message": f"当前 TG 登录环境已连续触发 Telegram 发码限制，系统暂停手机号登录 {retry} 秒，避免继续扩大风控。请优先使用 QR、tgnet.dat 或 auth_key。",
                "retry_after": retry,
            }
        min_interval = _env_int("TG_PHONE_LOGIN_MIN_INTERVAL_SECONDS", 45)
        last_attempt = float(state.get("last_attempt_ts") or 0)
        if last_attempt and now - last_attempt < min_interval:
            retry = max(1, int(min_interval - (now - last_attempt)))
            return {
                "code": "environment_rate_limit",
                "message": f"手机号登录请求过于密集。为隔离环境并降低 Telegram 风控，需等待 {retry} 秒后再试。",
                "retry_after": retry,
            }

    last_error = entry.get("last_error") if isinstance(entry.get("last_error"), dict) else {}
    last_code = str(last_error.get("code") or "")
    last_at = _parse_epoch(last_error.get("at"))
    if last_code in {"send_code_unavailable", "phone_number_flood", "flood_wait", "environment_cooldown"} and last_at:
        cooldown = int(last_error.get("retry_after") or _env_int("TG_PHONE_LOGIN_ACCOUNT_COOLDOWN_SECONDS", 1800))
        elapsed = now - last_at
        if elapsed < cooldown:
            retry = max(1, int(cooldown - elapsed))
            return {
                "code": "account_cooldown",
                "message": f"该账号/手机号刚触发过 Telegram 发码限制，剩余冷却约 {retry} 秒。继续请求通常不会产生新验证码。",
                "retry_after": retry,
            }
    return None


def _safe_component(value: str) -> str:
    safe = "".join(c for c in str(value or "") if c.isalnum() or c in "-_.")
    safe = safe.strip(". ")[:96]
    if safe.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *{f"COM{i}" for i in range(1, 10)}, *{f"LPT{i}" for i in range(1, 10)}}:
        safe = "_" + safe
    return safe or "default"


def _tg_name_parts(obj: Any) -> dict[str, str]:
    first = str(getattr(obj, "first_name", "") or "")
    last = str(getattr(obj, "last_name", "") or "")
    name = " ".join(x for x in (first, last) if x).strip() or str(getattr(obj, "username", "") or "")
    return {"first_name": first, "last_name": last, "name": name}


def _tg_dt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _tg_user_row(u: Any, *, mutual: bool | None = None, source: str = "telegram_contacts") -> dict[str, Any]:
    row = {
        "id": getattr(u, "id", None),
        "username": getattr(u, "username", None),
        "phone": getattr(u, "phone", None),
        "bot": bool(getattr(u, "bot", False)),
        "verified": bool(getattr(u, "verified", False)),
        "restricted": bool(getattr(u, "restricted", False)),
        "deleted": bool(getattr(u, "deleted", False)),
        "source": source,
        **_tg_name_parts(u),
    }
    if mutual is not None:
        row["mutual"] = bool(mutual)
    return row


def _tg_group_member_row(u: Any, *, dialog_id: Any, dialog_name: str, participant: Any = None) -> dict[str, Any]:
    participant = participant or getattr(u, "participant", None)
    role_name = type(participant).__name__.replace("ChannelParticipant", "") if participant else ""
    participant_data = _tl_normalized(participant) if participant is not None else {}
    row = {
        "dialog_id": dialog_id,
        "dialog_name": dialog_name,
        "id": getattr(u, "id", None),
        "username": getattr(u, "username", None),
        "phone": getattr(u, "phone", None),
        "bot": bool(getattr(u, "bot", False)),
        "verified": bool(getattr(u, "verified", False)),
        "restricted": bool(getattr(u, "restricted", False)),
        "deleted": bool(getattr(u, "deleted", False)),
        "role": role_name or "member",
        "admin_rights": bool(getattr(participant, "admin_rights", None)) if participant else False,
        "admin_rights_detail": _tl_normalized(getattr(participant, "admin_rights", None)) if participant else {},
        "banned_rights": _tl_normalized(getattr(participant, "banned_rights", None)) if participant else {},
        "creator": role_name.lower() == "creator",
        "date": _tg_dt(getattr(participant, "date", None)) if participant else "",
        "inviter_id": getattr(participant, "inviter_id", None) if participant else None,
        "promoted_by": getattr(participant, "promoted_by", None) if participant else None,
        "kicked_by": getattr(participant, "kicked_by", None) if participant else None,
        "rank": getattr(participant, "rank", None) if participant else None,
        "left": bool(getattr(participant, "left", False)) if participant else False,
        "via_request": bool(getattr(participant, "via_request", False)) if participant else False,
        "subscription_until_date": _tg_dt(getattr(participant, "subscription_until_date", None)) if participant else "",
        "participant_type": type(participant).__name__ if participant is not None else "",
        "participant": participant_data,
        "management_states": [{
            "source_filter": "default",
            "participant_type": type(participant).__name__ if participant is not None else "",
            "participant": participant_data,
        }],
        "source": "group_members",
        **_tg_name_parts(u),
    }
    return row


def _tg_saved_contact_row(c: Any) -> dict[str, Any]:
    return {
        "phone": getattr(c, "phone", None),
        "first_name": str(getattr(c, "first_name", "") or ""),
        "last_name": str(getattr(c, "last_name", "") or ""),
        "name": " ".join(x for x in (str(getattr(c, "first_name", "") or ""), str(getattr(c, "last_name", "") or "")) if x).strip(),
        "date": _tg_dt(getattr(c, "date", None)),
        "source": "saved_phone_contacts",
    }


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _now_stamp() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


def _ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def _read_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except Exception:
        return default


def _write_json_atomic(path: str, data: Any) -> None:
    if os.path.basename(path) == 'account.json' and isinstance(data, dict):
        data = copy.deepcopy(data)
        data.pop('phone_code_hash', None)
        (data.get('login_environment') or {}).pop('proxy_url', None)
    _ensure_dir(os.path.dirname(path))
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    try:
        for attempt in range(8):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                # Windows readers / scanners may briefly deny replacing the job file.
                # Keep the prior complete JSON intact and retry the atomic operation.
                if os.name != 'nt' or attempt == 7:
                    raise
                time.sleep(.025 * (attempt + 1))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _archive_relative(path: str) -> str:
    real = Path(path).resolve()
    base = Path(ACCOUNTS_DIR).resolve()
    if real.is_relative_to(base):
        return str(real.relative_to(base)).replace("\\", "/")
    for case_id, case in _case_registry().items():
        root = Path(case["root"]).resolve()
        if real.is_relative_to(root):
            return "case:" + case_id + "/" + str(real.relative_to(root)).replace("\\", "/")
    raise ValueError("证据路径不属于已登记案件")


def _resolve_archive_reference(reference: str) -> str:
    raw = str(reference or "")
    base = Path(ACCOUNTS_DIR).resolve()
    if raw.startswith("case:"):
        case_id, separator, raw = raw[5:].partition("/")
        case = _case_registry().get(case_id)
        if not separator or not case: return ""
        base = Path(case["root"]).resolve()
    else:
        for case in _case_registry().values():
            for prefix in case.get('reference_prefixes', []):
                if raw.replace('\\','/').startswith(prefix):
                    raw=raw.replace('\\','/')[len(prefix):]
                    base=Path(case['root']).resolve()
                    break
    if not raw or os.path.isabs(raw): return ""
    real = (base / raw).resolve()
    return str(real) if real.is_relative_to(base) else ""


def resolve_archive_media_path(relative_path: str) -> str:
    """Resolve only sealed Telegram media paths, never credentials or raw TL files."""
    raw = str(relative_path or "").strip()
    if raw.startswith('official:'):
        from .official_exports import resolve_media
        return resolve_media(raw)
    real = _resolve_archive_reference(raw)
    if not real or not os.path.isfile(real): return ""
    base = Path(ACCOUNTS_DIR).resolve()
    for case in _case_registry().values():
        root = Path(case['root']).resolve()
        if Path(real).is_relative_to(root): base=root; break
    parts = Path(real).relative_to(base).parts
    is_acquisition_media = any(
        part == "acquisitions" and i + 3 < len(parts) and parts[i + 2] == "media"
        for i, part in enumerate(parts)
    )
    is_legacy_media = (
        len(parts) >= 4
        and parts[0] == "dumps"
        and parts[2].startswith("media_")
    )
    return real if is_acquisition_media or is_legacy_media else ""


def _write_text_atomic(path: str, data: str) -> None:
    _ensure_dir(os.path.dirname(path))
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _copy_file_preserve(src: str, dst: str) -> str:
    _ensure_dir(os.path.dirname(dst))
    tmp = dst + ".tmp"
    with open(src, "rb") as rf, open(tmp, "wb") as wf:
        shutil.copyfileobj(rf, wf, length=1024 * 1024)
        wf.flush()
        os.fsync(wf.fileno())
    os.replace(tmp, dst)
    try:
        shutil.copystat(src, dst)
    except OSError:
        pass
    return dst


def _telethon_tl_layer() -> int | None:
    try:
        from telethon.tl import alltlobjects
        return int(getattr(alltlobjects, "LAYER", 0) or 0) or None
    except Exception:
        return None


def _tl_jsonable(value: Any, *, _depth: int = 0) -> Any:
    """Convert a Telethon TL value into deterministic JSON-compatible data."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        payload = bytes(value)
        return {
            "encoding": "base64",
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "data": base64.b64encode(payload).decode("ascii"),
        }
    if _depth >= 24:
        return {"type": type(value).__name__, "truncated_at_depth": _depth}
    if isinstance(value, dict):
        return {str(k): _tl_jsonable(v, _depth=_depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_tl_jsonable(v, _depth=_depth + 1) for v in value]
    if isinstance(value, set):
        rows = [_tl_jsonable(v, _depth=_depth + 1) for v in value]
        return sorted(
            rows,
            key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        )
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        try:
            return _tl_jsonable(to_dict(), _depth=_depth + 1)
        except Exception as exc:
            return {"type": type(value).__name__, "serialization_error": str(exc)[:200]}
    if hasattr(value, "__dict__"):
        return {
            "_": type(value).__name__,
            **{
                str(k): _tl_jsonable(v, _depth=_depth + 1)
                for k, v in vars(value).items()
                if not str(k).startswith("_")
            },
        }
    return str(value)


_TL_NORMALIZED_REDACT_KEYS = {"access_hash", "file_reference"}


def _tl_normalized(value: Any) -> Any:
    """Build a display/search projection while keeping operational references in raw TL only."""
    def redact(item: Any) -> Any:
        if isinstance(item, list):
            return [redact(v) for v in item]
        if not isinstance(item, dict):
            return item
        out: dict[str, Any] = {}
        for key, val in item.items():
            if key in _TL_NORMALIZED_REDACT_KEYS and val is not None:
                out[key] = {
                    "redacted_from_normalized": True,
                    "preserved_in": "raw/tl_objects.jsonl",
                }
            else:
                out[key] = redact(val)
        return out

    return redact(_tl_jsonable(value))


class _RawTLRecorder:
    """Append-only acquisition-local recorder for Telegram TL source objects."""

    def __init__(self, acq_root: str, acquisition_id: str):
        self.root = _ensure_dir(os.path.join(acq_root, "raw"))
        self.path = os.path.join(self.root, "tl_objects.jsonl")
        self.acquisition_id = acquisition_id
        self.layer = _telethon_tl_layer()
        self._lock = threading.RLock()
        self._fh = open(self.path, "a", encoding="utf-8", buffering=1)
        self.records = 0
        self.counts: dict[str, int] = {}
        self.errors: list[str] = []

    def record(self, kind: str, value: Any, **context: Any) -> dict[str, Any]:
        if value is None:
            return {}
        with self._lock:
            try:
                tl_bytes = b""
                if getattr(value, "CONSTRUCTOR_ID", None) is not None:
                    try:
                        tl_bytes = bytes(value)
                    except Exception:
                        tl_bytes = b""
                tl_dict = _tl_jsonable(value)
                canonical = json.dumps(
                    tl_dict,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
                payload = tl_bytes or canonical
                constructor_id = getattr(value, "CONSTRUCTOR_ID", None)
                constructor_hex = ""
                if constructor_id is not None:
                    constructor_hex = f"{int(constructor_id) & 0xffffffff:08x}"
                self.records += 1
                self.counts[kind] = self.counts.get(kind, 0) + 1
                row = {
                    "schema_version": 1,
                    "record": self.records,
                    "acquisition_id": self.acquisition_id,
                    "captured_at": _now(),
                    "kind": kind,
                    "tl_layer": self.layer,
                    "tl_type": type(value).__name__,
                    "constructor_id": constructor_hex,
                    "payload_sha256": hashlib.sha256(payload).hexdigest(),
                    "payload_size": len(payload),
                    "payload_encoding": "tl-binary-base64" if tl_bytes else "canonical-json",
                    "payload_origin": "telethon_object_reserialization",
                    "network_transport_captured": False,
                    "payload_base64": base64.b64encode(tl_bytes).decode("ascii") if tl_bytes else "",
                    "tl_dict": tl_dict,
                    "context": _tl_jsonable(context),
                }
                self._fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
                return {
                    "file": "raw/tl_objects.jsonl",
                    "record": self.records,
                    "kind": kind,
                    "tl_type": row["tl_type"],
                    "constructor_id": constructor_hex,
                    "payload_sha256": row["payload_sha256"],
                    "payload_origin": row["payload_origin"],
                }
            except Exception as exc:
                message = f"{kind}: {type(exc).__name__}: {exc}"[:300]
                self.errors.append(message)
                return {"kind": kind, "error": message}

    def close(self) -> None:
        with self._lock:
            if not self._fh.closed:
                self._fh.flush()
                self._fh.close()

    def summary(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "format": "telegram_tl_jsonl",
            "tl_layer": self.layer,
            "path": "raw/tl_objects.jsonl",
            "records": self.records,
            "counts": dict(sorted(self.counts.items())),
            "errors": list(self.errors),
            "payload_origin": "telethon_object_reserialization",
            "network_transport_captured": False,
        }


def _registry() -> dict[str, Any]:
    _ensure_dir(ACCOUNTS_DIR)
    reg = _read_json(_REGISTRY_PATH, {})
    return reg if isinstance(reg, dict) else {}


def _save_registry(reg: dict[str, Any]) -> None:
    _write_json_atomic(_REGISTRY_PATH, reg)


def _case_registry() -> dict[str, Any]:
    _ensure_dir(ACCOUNTS_DIR)
    reg = _read_json(_CASES_PATH, {})
    return reg if isinstance(reg, dict) else {}


def _save_case_registry(reg: dict[str, Any]) -> None:
    _write_json_atomic(_CASES_PATH, reg)


def _default_case_root(case_id: str, title: str = "") -> str:
    name = _safe_component(title or case_id or "unassigned")
    return os.path.join(ACCOUNTS_DIR, "cases", name)


def _unique_default_case_root(case_id: str, title: str, reg: dict[str, Any]) -> str:
    root = _default_case_root(case_id, title)
    root_abs = os.path.abspath(root)
    for cid, entry in reg.items():
        if cid == case_id or not isinstance(entry, dict):
            continue
        other = os.path.abspath(entry.get("root") or _default_case_root(cid, entry.get("title") or ""))
        if other == root_abs:
            return os.path.join(ACCOUNTS_DIR, "cases", f"{_safe_component(title or case_id)}_{_safe_component(case_id)}")
    return root


def _normalize_case_root(case_id: str, save_path: str = "") -> str:
    if not save_path:
        return _default_case_root(case_id)
    expanded = os.path.expanduser(str(save_path).strip())
    return os.path.abspath(expanded)


@_registry_transaction
def _case_entry_or_create(case_id: str = "", *, title: str = "", save_path: str = "") -> dict[str, Any]:
    cid = _safe_component(case_id or "unassigned")
    reg = _case_registry()
    entry = reg.get(cid)
    if save_path:
        target = Path(_normalize_case_root(cid, save_path)).resolve()
        if entry and Path(entry['root']).resolve() != target:
            raise ValueError('已有案件的存储位置不能直接改写，请使用原目录')
        for other_id, other in reg.items():
            if other_id == cid: continue
            other_root = Path(other['root']).resolve()
            if target.is_relative_to(other_root) or other_root.is_relative_to(target):
                raise ValueError('案件目录不能与其他案件重叠或互相包含')
    if not isinstance(entry, dict):
        entry = {
            "case_id": cid,
            "title": title or cid,
            "created_at": _now(),
            "updated_at": _now(),
        }
    if title:
        entry["title"] = title
    if save_path:
        entry["save_path"] = save_path
        entry["custom_save_path"] = True
        entry["root"] = _normalize_case_root(cid, save_path)
    else:
        entry.setdefault("save_path", "")
        if entry.get("custom_save_path") and entry.get("save_path"):
            entry["root"] = _normalize_case_root(cid, entry.get("save_path") or "")
        else:
            entry["custom_save_path"] = False
            default_root = _unique_default_case_root(cid, entry.get("title") or title or cid, reg)
            root = os.path.abspath(entry.get("root") or "")
            default_base = os.path.abspath(os.path.join(ACCOUNTS_DIR, "cases"))
            if not root:
                entry["root"] = default_root
            else:
                try:
                    if os.path.commonpath([root, default_base]) != default_base:
                        entry["root"] = default_root
                except ValueError:
                    entry["root"] = default_root
    entry.setdefault("case_id", cid)
    entry.setdefault("title", cid)
    entry["updated_at"] = _now()
    target = Path(entry['root']).resolve()
    for other_id, other in reg.items():
        if other_id == cid: continue
        other_root = Path(other['root']).resolve()
        if target.is_relative_to(other_root) or other_root.is_relative_to(target):
            raise ValueError('案件目录不能与其他案件重叠或互相包含')
        for old in other.get('previous_roots', []):
            historical = Path(old).resolve()
            if target.is_relative_to(historical) or historical.is_relative_to(target):
                raise ValueError('该目录保留为其他案件的历史来源路径，请选择新目录')
    _ensure_dir(entry["root"])
    reg[cid] = entry
    _save_case_registry(reg)
    return entry


def create_case(case_id: str, title: str = "", save_path: str = "") -> dict[str, Any]:
    return _case_entry_or_create(case_id, title=title, save_path=save_path)


def _case_entry(case_id: str = "") -> dict[str, Any]:
    cid = _safe_component(case_id or "unassigned")
    reg = _case_registry()
    entry = reg.get(cid)
    if not isinstance(entry, dict):
        entry = _case_entry_or_create(cid)
    return entry


def list_cases() -> list[dict[str, Any]]:
    reg = _case_registry()
    accounts = list_accounts()
    by_case: dict[str, list[dict[str, Any]]] = {}
    for acc in accounts:
        by_case.setdefault(_safe_component(acc.get("case_id") or "unassigned"), []).append(acc)
    for cid in list(by_case):
        if cid not in reg:
            reg[cid] = _case_entry_or_create(cid)
    out: list[dict[str, Any]] = []
    for cid, entry in reg.items():
        if not isinstance(entry, dict):
            continue
        case_accounts = by_case.get(cid, [])
        root = entry.get("root") or _default_case_root(cid, entry.get("title") or "")
        out.append({
            "case_id": cid,
            "title": entry.get("title") or cid,
            "root": root,
            "save_path": entry.get("save_path", ""),
            "custom_save_path": bool(entry.get("custom_save_path")),
            "created_at": entry.get("created_at"),
            "updated_at": entry.get("updated_at"),
            "accounts": case_accounts,
            "account_count": len(case_accounts),
            "acquisition_count": sum(len(a.get("acquisitions") or []) for a in case_accounts),
        })
    out.sort(key=lambda x: (x.get("updated_at") or x.get("created_at") or ""), reverse=True)
    return out


def _case_analysis_dir(case_id: str) -> str:
    entry = _case_entry(case_id)
    root = entry.get("root") or _default_case_root(_safe_component(case_id), entry.get("title") or "")
    path = os.path.join(root, "analysis")
    _ensure_dir(path)
    return path


def _victim_anchors_path(case_id: str) -> str:
    return os.path.join(_case_analysis_dir(case_id), "victim_anchors.json")


def _infer_anchor_type(value: str) -> str:
    raw = value.strip()
    low = raw.lower()
    compact = re.sub(r"[\s\-()]+", "", raw)
    id_compact = re.sub(r"[\s\-]+", "", raw)
    if re.fullmatch(r"\d{17}[\dXx]", id_compact) or re.fullmatch(r"\d{6}[*xX·….-]{2,}\d{4}", id_compact):
        return "id_card"
    if re.fullmatch(r"\+?\d{8,15}", compact):
        return "phone"
    if re.fullmatch(r"\d{5,15}", raw):
        return "tg_uid"
    if re.fullmatch(r"@?[a-zA-Z][a-zA-Z0-9_]{4,31}", raw):
        return "tg_username"
    if re.fullmatch(r"[0-9a-fA-F]{64}", raw):
        return "file_sha256"
    if low.startswith(("https://t.me/", "http://t.me/", "t.me/")) or "telegram.me/" in low:
        return "tg_link"
    if re.fullmatch(r"T[1-9A-HJ-NP-Za-km-z]{20,40}", raw):
        return "wallet"
    if re.fullmatch(r"\d{10,30}", raw):
        return "card_or_order"
    if re.fullmatch(r"\d+(?:,\d{3})*(?:\.\d{1,2})?", raw):
        return "amount"
    return "text_phrase"


_ANCHOR_TYPE_ALIASES = {
    "手机": "phone",
    "手机号": "phone",
    "电话": "phone",
    "username": "tg_username",
    "用户名": "tg_username",
    "tg用户名": "tg_username",
    "uid": "tg_uid",
    "用户id": "tg_uid",
    "tgid": "tg_uid",
    "身份证": "id_card",
    "身份证号": "id_card",
    "证件": "id_card",
    "证件号": "id_card",
    "id_card": "id_card",
    "identity_card": "id_card",
    "群": "tg_link",
    "群链接": "tg_link",
    "频道": "tg_link",
    "机器人": "tg_username",
    "bot": "tg_username",
    "链接": "tg_link",
    "金额": "amount",
    "转账金额": "amount",
    "订单": "order",
    "订单号": "order",
    "钱包": "wallet",
    "地址": "wallet",
    "银行卡": "card_or_order",
    "卡号": "card_or_order",
    "sha256": "file_sha256",
    "哈希": "file_sha256",
    "话术": "text_phrase",
    "关键词": "text_phrase",
    "昵称": "nickname",
    "姓名": "nickname",
}


def _normalize_anchor_type(value: str, anchor_type: str = "") -> str:
    raw = str(anchor_type or "").strip().lower().replace(" ", "_")
    if raw in {"", "auto"}:
        return _infer_anchor_type(value)
    return _ANCHOR_TYPE_ALIASES.get(raw, raw)


def _parse_victim_anchor_lines(text: str) -> list[dict[str, Any]]:
    anchors: list[dict[str, Any]] = []
    for idx, line in enumerate(str(text or "").splitlines(), 1):
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        source = "手工录入"
        victim_id = ""
        anchor_type = ""
        value = raw
        parts = [p.strip() for p in re.split(r"[,\t|｜]", raw) if p.strip()]
        if len(parts) >= 3:
            victim_id, anchor_type, value = parts[0], parts[1], parts[2]
            if len(parts) >= 4:
                source = parts[3]
        elif "：" in raw or ":" in raw:
            left, value = re.split(r"[:：]", raw, 1)
            left_parts = [p.strip() for p in re.split(r"[/／]", left) if p.strip()]
            if len(left_parts) >= 2:
                victim_id, anchor_type = left_parts[0], left_parts[1]
            else:
                anchor_type = left.strip()
        value = value.strip()
        if not value:
            continue
        anchors.append({
            "anchor_id": hashlib.sha256(f"{idx}:{raw}".encode("utf-8", "replace")).hexdigest()[:12],
            "victim_id": victim_id or "V001",
            "type": _normalize_anchor_type(value, anchor_type),
            "value": value,
            "source": source,
            "status": "active",
        })
    return anchors


def get_victim_anchors(case_id: str) -> dict[str, Any]:
    cid = _safe_component(case_id or "unassigned")
    path = _victim_anchors_path(cid)
    data = _read_json(path, {})
    if not isinstance(data, dict):
        data = {}
    data.setdefault("schema_version", 1)
    data.setdefault("case_id", cid)
    data.setdefault("victims", [])
    data.setdefault("anchors", [])
    data.setdefault("updated_at", "")
    data["path"] = path
    return data


def save_victim_anchors(case_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    cid = _safe_component(case_id or "unassigned")
    payload = payload or {}
    anchors: list[dict[str, Any]] = []
    if isinstance(payload.get("anchors"), list):
        for idx, item in enumerate(payload.get("anchors") or [], 1):
            if not isinstance(item, dict):
                continue
            value = str(item.get("value") or "").strip()
            if not value:
                continue
            anchors.append({
                "anchor_id": str(item.get("anchor_id") or hashlib.sha256(f"{idx}:{value}".encode()).hexdigest()[:12]),
                "victim_id": str(item.get("victim_id") or "V001").strip() or "V001",
                "type": _normalize_anchor_type(value, str(item.get("type") or "")),
                "value": value,
                "source": str(item.get("source") or "手工录入"),
                "status": str(item.get("status") or "active"),
            })
    if isinstance(payload.get("text"), str):
        anchors.extend(_parse_victim_anchor_lines(payload.get("text") or ""))
    seen: set[tuple[str, str, str]] = set()
    deduped: list[dict[str, Any]] = []
    for item in anchors:
        key = (str(item.get("victim_id")), str(item.get("type")), str(item.get("value")).casefold())
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    data = {
        "schema_version": 1,
        "case_id": cid,
        "victims": payload.get("victims") if isinstance(payload.get("victims"), list) else [],
        "anchors": deduped,
        "created_at": payload.get("created_at") or get_victim_anchors(cid).get("created_at") or _now(),
        "updated_at": _now(),
    }
    _write_json_atomic(_victim_anchors_path(cid), data)
    data["path"] = _victim_anchors_path(cid)
    return data


def _anchor_values(anchor: dict[str, Any]) -> list[str]:
    raw = str(anchor.get("value") or "").strip()
    if not raw:
        return []
    kind = str(anchor.get("type") or "")
    values = [raw]
    if kind == "phone":
        digits = re.sub(r"\D+", "", raw)
        if digits:
            values.extend([digits, f"+{digits}"])
    elif kind == "id_card":
        compact = re.sub(r"[\s\-]+", "", raw)
        values.append(compact)
        digits = re.sub(r"[^0-9Xx]", "", compact)
        if len(digits) >= 10:
            values.append(digits)
        if len(digits) >= 10:
            values.append(f"{digits[:6]}*{digits[-4:]}")
    elif kind == "tg_username":
        name = raw.strip().lstrip("@")
        values.extend([name, f"@{name}"])
    elif kind == "tg_link":
        values.append(raw.replace("https://", "").replace("http://", ""))
        m = re.search(r"(?:t\.me|telegram\.me)/([^/?#\s]+)", raw, re.I)
        if m:
            values.extend([m.group(1), f"@{m.group(1)}"])
    elif kind == "amount":
        no_comma = raw.replace(",", "")
        values.append(no_comma)
        if "." in no_comma:
            values.append(no_comma.rstrip("0").rstrip("."))
    out: list[str] = []
    for value in values:
        value = value.strip()
        if value and value not in out:
            out.append(value)
    return out


def _anchor_level(anchor_type: str, matched_field: str, value: str) -> str:
    strong = {"phone", "id_card", "tg_uid", "tg_username", "tg_link", "wallet", "order", "card_or_order", "file_sha256"}
    medium = {"amount", "nickname"}
    if anchor_type in strong:
        return "strong"
    if anchor_type in medium:
        return "medium"
    return "weak" if len(value) < 6 else "medium"


def _match_snippet(text: str, needle: str, radius: int = 80) -> str:
    low = text.casefold()
    idx = low.find(needle.casefold())
    if idx < 0:
        return text[: radius * 2]
    start = max(0, idx - radius)
    end = min(len(text), idx + len(needle) + radius)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return prefix + text[start:end] + suffix


def _id_card_match(hay: str, anchor_value: str) -> tuple[str, str] | tuple[str, str, str] | None:
    raw = re.sub(r"[\s\-]+", "", str(anchor_value or ""))
    if not raw:
        return None
    plain = re.sub(r"[^0-9Xx]", "", raw)
    prefix = plain[:6] if len(plain) >= 6 else ""
    suffix = plain[-4:] if len(plain) >= 4 else ""
    if len(plain) >= 10 and prefix and suffix:
        pattern = re.compile(rf"{re.escape(prefix)}[\dXx*·…\.\-_\s]{{0,12}}{re.escape(suffix)}")
        match = pattern.search(hay)
        if match:
            return anchor_value, _match_snippet(hay, match.group(0))
    if len(plain) == 18 and plain.casefold() in re.sub(r"[\s\-]+", "", hay).casefold():
        return anchor_value, _match_snippet(hay, plain)
    if 6 <= len(plain) < 10 and plain.isdigit():
        pattern = re.compile(rf"(?<!\d){re.escape(plain)}[\dXx*·…\.\-_\s]{{0,18}}")
        match = pattern.search(hay)
        if match:
            return anchor_value, _match_snippet(hay, match.group(0)), "weak"
    return None


def _field_match(text: Any, anchor: dict[str, Any]) -> tuple[str, str] | tuple[str, str, str] | None:
    hay = str(text or "")
    if not hay:
        return None
    if anchor.get("type") == "id_card":
        return _id_card_match(hay, str(anchor.get("value") or ""))
    hay_fold = hay.casefold()
    for value in _anchor_values(anchor):
        if not value:
            continue
        if value.casefold() in hay_fold:
            return value, _match_snippet(hay, value)
        if anchor.get("type") == "phone":
            digits = re.sub(r"\D+", "", hay)
            needle = re.sub(r"\D+", "", value)
            if needle and needle in digits:
                return value, _match_snippet(hay, str(text))
    return None


def _victim_match_targets(data: dict[str, Any], acquisition_id: str = "") -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    for dlg in data.get("dialogs", []):
        dialog_meta = {
            "dialog_id": dlg.get("id"),
            "dialog_name": dlg.get("name"),
            "dialog_type": dlg.get("dialog_type_label") or dlg.get("dialog_type"),
        }
        for field in ("name", "username", "about", "description", "intro", "notice", "announcement", "pinned_message_text"):
            if dlg.get(field):
                targets.append({**dialog_meta, "kind": "dialog", "field": f"dialog.{field}", "text": dlg.get(field)})
        for m in dlg.get("messages", []):
            if acquisition_id and not any(str(s.get("acquisition_id")) == str(acquisition_id) for s in m.get("sources", [])):
                continue
            for field in ("text", "media_file", "media_sha256", "media_ocr_text", "ocr_text", "image_text"):
                if m.get(field):
                    targets.append({
                        **dialog_meta,
                        "kind": "message",
                        "field": f"message.{field}",
                        "text": m.get(field),
                        "message_id": m.get("id"),
                        "date": m.get("date", ""),
                        "out": m.get("out"),
                        "sender_id": m.get("sender_id"),
                        "sources": m.get("sources", []),
                    })
    for section, rows in (
        ("contacts", data.get("contacts") or []),
        ("saved_contacts", data.get("saved_contacts") or []),
        ("frequent_contacts", data.get("frequent_contacts") or []),
        ("group_members", data.get("group_members") or []),
    ):
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            for field in ("id", "username", "phone", "name", "first_name", "last_name", "title", "dialog_name", "group_name"):
                if row.get(field):
                    targets.append({
                        "kind": section,
                        "field": f"{section}.{field}",
                        "text": row.get(field),
                        "row_index": idx,
                        "dialog_id": row.get("dialog_id"),
                        "dialog_name": row.get("dialog_name") or row.get("group_name"),
                        "sender_id": row.get("id"),
                        "sources": row.get("sources", []),
                    })
    return targets


def victim_matches_for_account(name: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = payload or {}
    entry = _account_entry(name)
    case_id = _safe_component(payload.get("case_id") or entry.get("case_id") or "unassigned")
    if isinstance(payload.get("anchors"), list) or isinstance(payload.get("text"), str):
        anchors = save_victim_anchors(case_id, payload).get("anchors", [])
    else:
        anchors = get_victim_anchors(case_id).get("anchors", [])
    anchors = [a for a in anchors if isinstance(a, dict) and str(a.get("status") or "active") != "disabled" and str(a.get("value") or "").strip()]
    data = acquisition_data(name)
    acquisition_id = str(payload.get("acquisition_id") or "")
    limit = int(payload.get("limit") or 1000)
    hits: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for target in _victim_match_targets(data, acquisition_id=acquisition_id):
        for anchor in anchors:
            found = _field_match(target.get("text"), anchor)
            if not found:
                continue
            matched_value, snippet = found[0], found[1]
            level_override = found[2] if len(found) > 2 else ""
            match_level = str(level_override or _anchor_level(str(anchor.get("type") or ""), str(target.get("field") or ""), matched_value))
            key = (
                str(anchor.get("anchor_id")),
                str(target.get("kind")),
                str(target.get("dialog_id")),
                str(target.get("message_id") or target.get("row_index") or ""),
                str(target.get("field")),
            )
            if key in seen:
                continue
            seen.add(key)
            evidence_ref = target.get("field") or ""
            if target.get("kind") == "message":
                evidence_ref = f"dialog:{target.get('dialog_id')}#message:{target.get('message_id')}"
            elif target.get("kind") in {"contacts", "saved_contacts", "frequent_contacts", "group_members"}:
                evidence_ref = f"{target.get('kind')}#{target.get('row_index')}"
            hits.append({
                "victim_id": anchor.get("victim_id") or "V001",
                "anchor_id": anchor.get("anchor_id"),
                "anchor_type": anchor.get("type"),
                "anchor_value": anchor.get("value"),
                "anchor_source": anchor.get("source"),
                "matched_value": matched_value,
                "match_level": match_level,
                "account": name,
                "case_id": case_id,
                "kind": target.get("kind"),
                "matched_field": target.get("field"),
                "dialog_id": target.get("dialog_id"),
                "dialog_name": target.get("dialog_name"),
                "message_id": target.get("message_id"),
                "date": target.get("date", ""),
                "out": target.get("out"),
                "sender_id": target.get("sender_id"),
                "snippet": snippet,
                "sources": target.get("sources", []),
                "evidence_ref": evidence_ref,
                "review_status": "pending" if match_level == "weak" else "candidate",
                "proof_purpose": "证明嫌疑人 TG 数据中出现本案被害人锚点对应信息",
            })
            if len(hits) >= limit:
                break
        if len(hits) >= limit:
            break
    hits.sort(key=lambda h: (h.get("match_level") == "strong", h.get("date") or ""), reverse=True)
    return {
        "case_id": case_id,
        "account": name,
        "anchors": anchors,
        "hits": hits,
        "total": len(hits),
        "summary": {
            "anchors": len(anchors),
            "strong": sum(1 for h in hits if h.get("match_level") == "strong"),
            "medium": sum(1 for h in hits if h.get("match_level") == "medium"),
            "weak": sum(1 for h in hits if h.get("match_level") == "weak"),
        },
    }


def victim_matches_for_case(case_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    cid = _safe_component(case_id or "unassigned")
    payload = dict(payload or {})
    payload["case_id"] = cid
    accounts = [a for a in list_accounts() if _safe_component(a.get("case_id") or "unassigned") == cid]
    all_hits: list[dict[str, Any]] = []
    account_rows: list[dict[str, Any]] = []
    for acc in accounts:
        name = str(acc.get("name") or "")
        if not name:
            continue
        try:
            row = victim_matches_for_account(name, payload)
        except FileNotFoundError:
            continue
        account_rows.append({"account": name, "total": row.get("total", 0), "summary": row.get("summary", {})})
        all_hits.extend(row.get("hits") or [])
    all_hits.sort(key=lambda h: (h.get("match_level") == "strong", h.get("date") or ""), reverse=True)
    anchors = get_victim_anchors(cid).get("anchors", [])
    return {
        "case_id": cid,
        "accounts": account_rows,
        "anchors": anchors,
        "hits": all_hits,
        "total": len(all_hits),
        "summary": {
            "anchors": len(anchors),
            "accounts": len(account_rows),
            "strong": sum(1 for h in all_hits if h.get("match_level") == "strong"),
            "medium": sum(1 for h in all_hits if h.get("match_level") == "medium"),
            "weak": sum(1 for h in all_hits if h.get("match_level") == "weak"),
        },
    }


def _account_root(entry: dict[str, Any]) -> str:
    from .account_isolation import root_for
    _case_entry(entry.get('case_id') or 'unassigned')
    canonical = str(root_for(entry))
    if entry.get('account_root') and Path(entry['account_root']).resolve() == Path(canonical):
        return entry['account_root']
    if not entry.get('account_root'):
        case = _case_entry(entry.get('case_id') or 'unassigned')
        canonical = str(Path(case['root'])/'accounts'/entry['account_id'])
    entry["account_root"] = canonical
    return canonical


def _account_paths(entry: dict[str, Any]) -> dict[str, str]:
    root = _account_root(entry)
    return {
        "root": root,
        "private": os.path.join(root, "private"),
        "state": os.path.join(root, "state"),
        "acquisitions": os.path.join(root, "acquisitions"),
        "intake": os.path.join(root, "intake"),
        "session": os.path.join(root, "private", "account.session"),
        "account_json": os.path.join(root, "account.json"),
        "cursors": os.path.join(root, "state", "cursors.json"),
    }


def _ensure_account(entry: dict[str, Any]) -> dict[str, Any]:
    paths = _account_paths(entry)
    for key in ("root", "private", "state", "acquisitions", "intake"):
        _ensure_dir(paths[key])
    _migrate_legacy_session(entry, paths)
    return paths


def _migrate_legacy_session(entry: dict[str, Any], paths: dict[str, str]) -> None:
    """Copy old flat session files into the new private account space.

    The legacy files are left in place so historical credentials are not
    destructively moved; revoke_account removes both canonical and legacy paths.
    """
    from .account_isolation import vault_path
    canonical = paths["session"]
    if entry.get('status') == 'revoked' or vault_path(entry).exists():
        entry['session'] = canonical
        return
    if os.path.isfile(canonical):
        entry["session"] = canonical
        return
    candidates = []
    old = entry.get("session")
    if old:
        candidates.append(old)
    if entry.get("name"):
        candidates.append(os.path.join(ACCOUNTS_DIR, f"{_safe_component(entry['name'])}.session"))
    for cand in candidates:
        if not cand:
            continue
        cand_abs = cand if os.path.isabs(cand) else os.path.join(ACCOUNTS_DIR, cand)
        if os.path.abspath(cand_abs) == os.path.abspath(canonical):
            continue
        if os.path.isfile(cand_abs):
            _copy_file_preserve(cand_abs, canonical)
            entry["session"] = canonical
            entry["legacy_session"] = cand_abs
            entry["session_migrated_from"] = _archive_relative(cand_abs)
            entry["updated_at"] = _now()
            return
    entry["session"] = canonical


@_registry_transaction
def _account_entry(name: str) -> dict[str, Any]:
    reg = _registry()
    acc = reg.get(name)
    if not acc:
        acc = next((e for e in reg.values() if e.get('account_id') == name), None)
        if acc: name = acc['name']
    if not acc:
        raise KeyError(f"账号不存在: {name}")
    if not isinstance(acc, dict):
        raise ValueError(f"账号记录损坏: {name}")
    before = copy.deepcopy(acc)
    acc.setdefault("name", name)
    acc.setdefault("account_id", _safe_component(name))
    acc.setdefault("case_id", "unassigned")
    _ensure_account(acc)
    if acc != before: _update_account(name, acc)
    return acc


@_registry_transaction
def _account_entry_or_create(name: str, dc_id: int | None = None,
                             case_id: str = "", save_path: str = "") -> dict[str, Any]:
    reg = _registry()
    acc = reg.get(name)
    if not acc:
        acc = next((e for e in reg.values() if e.get('account_id') == name), None)
        if acc: name = acc['name']
    if acc and case_id and acc.get('case_id', 'unassigned') != _safe_component(case_id):
        raise ValueError('该账号属于其他案件，请从账号中心选择正确档案，不能直接改写所属案件')
    if acc and acc.get('identity_id') and acc['identity_id'] != acc['account_id']:
        raise ValueError('案件关联档案不能导入或替换凭据，请在原登录身份档案授权')
    if case_id or save_path:
        _case_entry_or_create(case_id or (acc or {}).get("case_id") or "unassigned", save_path=save_path)
    if not isinstance(acc, dict):
        acc = _default_account_entry(name, dc_id, case_id=case_id or "unassigned")
    acc.setdefault("name", name)
    acc.setdefault("account_id", _safe_component(name))
    acc.setdefault("case_id", "unassigned")
    if case_id and acc.get("case_id") != _safe_component(case_id) and not acc.get("acquisitions"):
        acc["case_id"] = _safe_component(case_id)
        acc.pop("account_root", None)
    if dc_id is not None:
        acc["dc_id"] = dc_id
    if acc.get('status') == 'revoked': acc['status'] = 'authorizing'
    _ensure_account(acc)
    acc = _update_account(name, acc)
    from .account_isolation import read_vault
    login = read_vault(acc).get('login', {})
    if login.get('phone_code_hash'): acc['phone_code_hash'] = login['phone_code_hash']
    return acc


@_registry_transaction
def _update_account(name: str, entry: dict[str, Any]) -> dict[str, Any]:
    reg = _registry()
    current = reg.get(name) or {}
    if current.get('display_revision', 0) > entry.get('display_revision', 0):
        entry['display_name'] = current.get('display_name', name)
        entry['display_revision'] = current['display_revision']
    if current.get('association_revision', 0) > entry.get('association_revision', 0):
        entry['association_status'] = current['association_status']
        entry['association_revision'] = current['association_revision']
    stored = copy.deepcopy(entry)
    if 'phone_code_hash' in stored:
        from .account_isolation import write_vault
        write_vault(entry, login={'phone_code_hash': stored.pop('phone_code_hash')})
    reg[name] = stored
    _save_registry(reg)
    _write_json_atomic(_account_paths(entry)['account_json'], entry)
    return entry


@dataclass
class Account:
    name: str
    source: str = ""
    dc_id: int | None = None
    phone: str = ""
    meta: dict = field(default_factory=dict)


def _default_account_entry(name: str, dc_id: int | None = None,
                           *, case_id: str = "unassigned") -> dict[str, Any]:
    account_id = uuid.uuid4().hex
    entry = {
        "name": name,
        "account_id": account_id,
        "case_id": _safe_component(case_id or "unassigned"),
        "source": "",
        "dc_id": dc_id,
        "phone": "",
        "verified": False,
        "created_at": _now(),
        "updated_at": _now(),
        "status": "active",
        "meta": {},
        "dumps": [],
        "acquisitions": [],
    }
    _ensure_account(entry)
    return entry


def _account_summary(entry: dict[str, Any]) -> dict[str, Any]:
    paths = _account_paths(entry)
    acquisitions = list_acquisitions(entry["name"])
    latest = acquisitions[0] if acquisitions else None
    login_environment = _account_login_environment(entry)
    result = {
        "name": entry.get("name"),
        "display_name": entry.get('display_name') or entry.get('meta', {}).get('name') or entry.get('name'),
        "telegram_user_id": entry.get('telegram_user_id'),
        "account_id": entry.get("account_id"),
        "case_id": entry.get("case_id"),
        "account_root": paths["root"],
        "session": paths["session"],
        "source": entry.get("source", ""),
        "offline_only": entry.get("source") == "official_export",
        "import_directory": entry.get("import_directory", ""),
        "import_format": entry.get("import_format", ""),
        "dc_id": entry.get("dc_id"),
        "phone": entry.get("phone", ""),
        "verified": bool(entry.get("verified")),
        "status": entry.get("status", "active"),
        "credential_error": entry.get('credential_error', ''),
        "meta": entry.get("meta", {}),
        "login_environment": login_environment,
        "last_error": entry.get("last_error"),
        "created_at": entry.get("created_at"),
        "updated_at": entry.get("updated_at"),
        "acquisitions": acquisitions,
        "latest_acquisition": latest,
        "dumps": entry.get("dumps", []),  # legacy compatibility
    }
    from .account_isolation import public_account
    return public_account(result)


@_registry_transaction
def list_accounts() -> list[dict]:
    reg = _registry()
    out = []
    dirty = False
    for name, entry in reg.items():
        if not isinstance(entry, dict):
            continue
        before = copy.deepcopy(entry)
        entry.setdefault("name", name)
        entry.setdefault("account_id", _safe_component(name))
        entry.setdefault("case_id", "unassigned")
        try:
            _ensure_account(entry)
            out.append(_account_summary(entry))
        except ValueError as exc:
            from .account_isolation import public_account
            out.append(public_account({**entry, 'credential_error': str(exc), 'acquisitions': [], 'latest_acquisition': None}))
        dirty = dirty or entry != before
    if dirty:
        _save_registry(reg)
    out.sort(key=lambda x: (x.get("updated_at") or x.get("created_at") or ""), reverse=True)
    return out


# ---------- 从缴获数据提取 auth_key ----------

def parse_tgnet(path: str) -> list[dict]:
    import struct

    data = open(path, "rb").read()
    out, seen = [], set()
    marker = b"\xfe\x00\x01\x00"
    i = 0
    while True:
        j = data.find(marker, i)
        if j < 0:
            break
        i = j + 4
        key = data[j + 4:j + 4 + 256]
        if len(key) != 256 or len(set(key)) < 120:
            continue
        h = key.hex()
        if h in seen:
            continue
        seen.add(h)
        after = j + 4 + 256
        key_id = ""
        if after + 8 <= len(data):
            key_id = hex(struct.unpack_from("<q", data, after)[0])
        out.append({"auth_key": h, "key_id": key_id, "offset": j, "entropy": len(set(key))})
    return out


def import_from_tgnet(name: str, tgnet_path: str, dc_id: int,
                      *, case_id: str = "", save_path: str = "") -> dict:
    cands = parse_tgnet(tgnet_path)
    if not cands:
        raise ValueError("tgnet.dat 无明文 auth_key(可能是加密/fork版,改用 Frida dump)")
    best = max(cands, key=lambda c: c["entropy"])
    return import_authkey(name, dc_id, best["auth_key"], case_id=case_id,
                          save_path=save_path,
                          intake_source=tgnet_path, intake_kind="tgnet")


def import_from_backup(name: str, path: str, dc_id: int, *, case_id: str = "",
                       save_path: str = "") -> dict:
    import glob as _glob
    import tempfile
    from apkfx.collectors import imparse

    head = b""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError as e:
        raise ValueError(f"读文件失败: {e}")
    intake_source = path
    with tempfile.TemporaryDirectory(prefix="packagetrace-tgbak-") as dest:
        if head.startswith(b"ANDROID BACKUP"):
            imparse.unpack_ab(path, dest)
            tgnets = _glob.glob(os.path.join(dest, "**", "tgnet.dat"), recursive=True)
            if not tgnets:
                raise ValueError("备份里没找到 tgnet.dat(可能该App未含在备份/被排除)")
        else:
            tgnets = [path]
        for t in tgnets:
            cands = parse_tgnet(t)
            if cands:
                best = max(cands, key=lambda c: c["entropy"])
                return import_authkey(
                    name, dc_id, best["auth_key"], case_id=case_id,
                    save_path=save_path,
                    intake_source=intake_source, intake_kind="backup",
                )
    raise ValueError("未找到明文 auth_key(数据加密/账号未登录/非官方Telegram)")


# ---------- 入账 A: auth_key 导入 ----------

def _preserve_intake(entry: dict[str, Any], source: str, kind: str,
                     *, auth_key: bytes | None = None) -> dict[str, Any]:
    record: dict[str, Any] = {
        "kind": kind,
        "source": source,
        "preserved": "",
        "sha256": "",
        "size": 0,
        "captured_at": _now(),
    }
    if auth_key:
        record["auth_key_sha256"] = hashlib.sha256(auth_key).hexdigest()
    if source and os.path.isfile(source):
        paths = _account_paths(entry)
        base = _safe_component(os.path.basename(source))
        rel = os.path.join("intake", f"{_now_stamp()}_{base}")
        dst = os.path.join(paths["root"], rel)
        _copy_file_preserve(source, dst)
        record.update({
            "preserved": _archive_relative(dst),
            "sha256": _sha256_file(dst),
            "size": os.path.getsize(dst),
        })
    return record

def import_authkey(name: str, dc_id: int, auth_key: bytes | str,
                   *, host: str | None = None, port: int = 443,
                   case_id: str = "", save_path: str = "", intake_source: str = "",
                   intake_kind: str = "authkey") -> dict:
    from telethon.crypto import AuthKey
    from . import account_isolation as isolation

    if isinstance(auth_key, str):
        auth_key = bytes.fromhex(auth_key.strip())
    if len(auth_key) != 256:
        raise ValueError(f"auth_key 必须 256 字节,当前 {len(auth_key)}")
    entry = _account_entry_or_create(name, case_id=case_id, save_path=save_path)
    name = entry['name']
    gate = isolation.lock_for(entry)
    if not gate.acquire(False): raise ValueError('此账号正在使用，不能替换登录凭据')
    try:
        if _active_job_for_account(entry['account_id']):
            raise ValueError('此账号正在采集，不能替换登录凭据')
        entry.update(source=intake_kind, dc_id=dc_id, verified=False, updated_at=_now())
        ip, p = (host, port) if host else DC_IP.get(dc_id, DC_IP[2])
        isolation.credential_config(entry)
        sess = isolation.make_session(entry)
        sess.set_dc(dc_id, ip, p)
        sess.auth_key = AuthKey(auth_key)
        sess.save()
        sess.close()
        entry['status'] = 'active'
        entry['session'] = _account_paths(entry)['session']
        entry['intake'] = _preserve_intake(entry, intake_source, intake_kind, auth_key=auth_key)
        entry.setdefault('intakes', []).append(entry['intake'])
        return _update_account(name, entry)
    finally:
        gate.release()


# ---------- 入账 C: 手机号 + 验证码 ----------

_CODE_TYPE = {
    "SentCodeTypeApp": "Telegram应用内(发到该号已登录的其他Telegram会话)",
    "SentCodeTypeSms": "短信SMS",
    "SentCodeTypeCall": "语音来电播报",
    "SentCodeTypeFlashCall": "闪拨(看来电号码尾号)",
    "SentCodeTypeMissedCall": "未接来电(看来电尾号)",
    "SentCodeTypeFragmentSms": "Fragment匿名号短信",
    "SentCodeTypeSetUpEmailRequired": "需先设置邮箱",
    "SentCodeTypeEmailCode": "邮箱验证码",
}


def normalize_phone_e164(phone: str) -> str:
    return re.sub(r"[\s\-()]", "", str(phone or ""))


def validate_phone_e164(phone: str) -> str:
    normalized = normalize_phone_e164(phone)
    if not normalized:
        raise ValueError("请输入手机号，格式示例：+8618666336842")
    if normalized.startswith("00"):
        raise ValueError("手机号不要使用 0086 写法，请改为 +86，例如 +8618666336842")
    if not normalized.startswith("+"):
        raise ValueError("手机号必须使用国际格式并以 + 开头，例如 +8618666336842")
    if not re.fullmatch(r"\+[1-9]\d{6,14}", normalized):
        raise ValueError("手机号格式不符合 E.164：+ 后接 7-15 位数字，国家码不能为 0")
    return normalized


async def _live_send_code(name: str, phone: str, *, case_id: str = "", save_path: str = ""):
    from telethon import errors, functions

    phone = validate_phone_e164(phone)
    entry = _account_entry_or_create(name, case_id=case_id, save_path=save_path)
    client = _telethon_client(entry)
    resent = False
    sent_at = _now()

    def _record_send_failure(error_code: str, message: str, *, retry_after: int | None = None, record_event: bool = True):
        if record_event:
            _record_phone_login_event(name, phone, "failure", error_code)
        entry.update({
            "name": name,
            "source": "phone",
            "phone": phone,
            "verified": False,
            "last_error": {
                "code": error_code,
                "message": message,
                "retry_after": retry_after,
                "at": sent_at,
            },
            "updated_at": sent_at,
        })
        if error_code in {"send_code_unavailable", "phone_code_expired"}:
            entry.pop("phone_code_hash", None)
        _write_json_atomic(_account_paths(entry)["account_json"], entry)
        _update_account(name, entry)
        return {
            "sent": False,
            "phone": phone,
            "error_code": error_code,
            "message": message,
            "retry_after": retry_after,
            "code_sent_at": sent_at,
            "code_type": entry.get("code_type", ""),
            "next_type": entry.get("next_type", ""),
            "login_environment": entry.get("login_environment", {}),
        }

    guard = _phone_login_guard(entry, phone)
    if guard:
        return _record_send_failure(guard["code"], guard["message"], retry_after=guard.get("retry_after"), record_event=False)

    _record_phone_login_event(name, phone, "attempt")
    try:
        await client.connect()
        prior_hash = str(entry.get("phone_code_hash") or "")
        prior_phone = validate_phone_e164(entry.get("phone") or phone) if entry.get("phone") else ""
        if prior_hash and prior_phone == phone:
            try:
                sent = await client(functions.auth.ResendCodeRequest(phone, prior_hash))
                resent = True
            except errors.PhoneCodeExpiredError:
                entry.pop("phone_code_hash", None)
                sent = await client.send_code_request(phone)
        else:
            sent = await client.send_code_request(phone)
        ttype = type(sent.type).__name__
        ntype = type(sent.next_type).__name__ if sent.next_type else ""
    except errors.SendCodeUnavailableError:
        return _record_send_failure(
            "send_code_unavailable",
            "Telegram 返回当前号码可用的发码方式已经用完；短时间内不会再产生新的短信/应用内验证码。请等待冷却后再试，或改用 QR 登录、tgnet.dat/auth_key 导入。",
        )
    except errors.PhoneNumberFloodError:
        return _record_send_failure(
            "phone_number_flood",
            "Telegram 对该手机号触发了发码频率限制。请等待较长冷却时间后再试，继续点击只会延长限制。",
        )
    except errors.FloodWaitError as exc:
        return _record_send_failure(
            "flood_wait",
            f"Telegram 要求等待 {getattr(exc, 'seconds', 0)} 秒后才能再次请求验证码。",
            retry_after=int(getattr(exc, "seconds", 0) or 0),
        )
    except errors.PhoneNumberInvalidError:
        return _record_send_failure(
            "phone_number_invalid",
            "Telegram 判断该手机号无效。请核对国家码和号码是否与目标账号一致。",
        )
    except errors.PhoneNumberBannedError:
        return _record_send_failure(
            "phone_number_banned",
            "Telegram 判断该手机号已被封禁，手机号登录不可用。",
        )
    finally:
        await client.disconnect()
    timeout = getattr(sent, "timeout", None)
    _record_phone_login_event(name, phone, "sent")
    entry.update({
        "name": name,
        "source": "phone",
        "phone": phone,
        "code_type": _CODE_TYPE.get(ttype, ttype),
        "next_type": _CODE_TYPE.get(ntype, ntype),
        "resent": resent,
        "code_sent_at": sent_at,
        "code_timeout_seconds": timeout,
        "session": _account_paths(entry)["session"],
        "verified": False,
        "last_error": None,
        "login_environment": _account_login_environment(entry),
        "phone_code_hash": sent.phone_code_hash,
        "updated_at": sent_at,
    })
    _write_json_atomic(_account_paths(entry)["account_json"], entry)
    _update_account(name, entry)
    return {
        "sent": True,
        "resent": resent,
        "phone": phone,
        "code_type": entry["code_type"],
        "next_type": entry["next_type"],
        "code_sent_at": sent_at,
        "code_timeout_seconds": timeout,
        "login_environment": entry.get("login_environment", {}),
    }


async def _live_sign_in(name: str, code: str, password: str = ""):
    from telethon.errors import SessionPasswordNeededError

    entry = _account_entry_or_create(name)
    client = _telethon_client(entry)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            if password:
                await client.sign_in(password=password)
            else:
                try:
                    await client.sign_in(entry.get("phone"), code, phone_code_hash=entry.get("phone_code_hash"))
                except SessionPasswordNeededError:
                    return {"need_password": True}
        me = await client.get_me()
        from .account_isolation import bind_identity, write_vault
        bind_identity(entry, me)
        entry.update(verified=True, status="active", meta={"id": me.id,
            "username": me.username, **_tg_name_parts(me)}, updated_at=_now())
        entry.pop('phone_code_hash', None)
        write_vault(entry, login={})
        _update_account(name, entry)
        return {"verified": True, "me": entry["meta"]}
    finally:
        await client.disconnect()


# ---------- 取证封存 ----------

_MEDIA_SUFFIX = {
    "photo": "photo",
    "video": "video",
    "voice": "voice",
    "audio": "audio",
    "document": "document",
    "sticker": "sticker",
}
_ALLOWED_MEDIA_TYPES = set(_MEDIA_SUFFIX.values())


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off", ""}
    return bool(value)


def _bounded_int(value: Any, default: int, *, lo: int, hi: int, field: str) -> int:
    if value in (None, ""):
        return default
    try:
        out = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} 必须是整数") from exc
    if out < lo or out > hi:
        raise ValueError(f"{field} 超出范围 {lo}..{hi}: {out}")
    return out


def _telethon_limit(value: Any) -> int | None:
    """Convert APK_FX quantity boundary to Telethon semantics.

    APK_FX uses 0 for "unlimited"; Telethon expects None for that.
    """
    try:
        out = int(value or 0)
    except (TypeError, ValueError):
        out = 0
    return out if out > 0 else None


def _dialog_id_int(value: Any) -> int:
    try:
        out = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("dialog_ids 必须是整数") from exc
    if out == 0 or out < -(10**18) or out > 10**18:
        raise ValueError(f"dialog_ids 超出范围 -10^18..10^18 且不能为 0: {out}")
    return out


def _parse_datetime(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"日期格式无效: {value}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _message_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        dt = _parse_datetime(value)
        if dt is None:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _media_kind(message) -> str:
    if not getattr(message, "media", None):
        return ""
    for attr, kind in _MEDIA_SUFFIX.items():
        if getattr(message, attr, None):
            return kind
    return type(message.media).__name__.replace("MessageMedia", "").lower() or "media"


def _reaction_summary(reactions: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in getattr(reactions, "results", None) or []:
        reaction = getattr(item, "reaction", None)
        kind = type(reaction).__name__.replace("Reaction", "").lower() or "reaction"
        value = (
            getattr(reaction, "emoticon", None)
            or getattr(reaction, "document_id", None)
            or kind
        )
        rows.append({
            "type": kind,
            "value": str(value),
            "count": int(getattr(item, "count", 0) or 0),
            "chosen": getattr(item, "chosen_order", None) is not None,
        })
    return rows


def _dialog_entity_kind(entity: Any) -> str:
    """Map the concrete Telethon entity class to the matching full-entity RPC family."""
    name = type(entity).__name__.lower()
    if name.startswith("user") or name.endswith("user"):
        return "user"
    if name.startswith("channel") or name.endswith("channel"):
        return "channel"
    if name.startswith("chat") or name.endswith("chat"):
        return "chat"
    return "unknown"


def _entity_summary(entity: Any) -> dict[str, Any]:
    """Build a compact normalized projection of the peer object itself."""
    if entity is None:
        return {}
    row: dict[str, Any] = {
        "entity_type": _dialog_entity_kind(entity),
        "entity_class": type(entity).__name__,
        "id": getattr(entity, "id", None),
        "username": getattr(entity, "username", None),
        "phone": getattr(entity, "phone", None),
        "title": getattr(entity, "title", None),
        **_tg_name_parts(entity),
    }
    for field in (
        "date", "participants_count", "stories_max_id", "color", "profile_color",
        "emoji_status", "restriction_reason", "usernames", "photo", "status",
    ):
        value = getattr(entity, field, None)
        if value not in (None, "", [], {}):
            row[field] = _tl_normalized(value)
    row["flags"] = {
        field: bool(getattr(entity, field, False))
        for field in (
            "self", "contact", "mutual_contact", "deleted", "bot", "verified",
            "restricted", "scam", "fake", "premium", "support", "creator",
            "broadcast", "megagroup", "forum", "gigagroup", "noforwards",
            "join_to_send", "join_request", "stories_hidden", "stories_unavailable",
        )
    }
    return row


_FULL_ENTITY_SUMMARY_FIELDS = (
    "about", "common_chats_count", "blocked", "phone_calls_available",
    "phone_calls_private", "can_pin_message", "has_scheduled", "video_calls_available",
    "voice_messages_forbidden", "translations_disabled", "stories_pinned_available",
    "blocked_my_stories_from", "wallpaper_overridden", "contact_require_premium",
    "read_dates_private", "sponsored_enabled", "can_view_revenue", "can_view_stars_revenue",
    "id", "participants_count", "admins_count", "kicked_count", "banned_count",
    "online_count", "read_inbox_max_id", "read_outbox_max_id", "unread_count",
    "chat_photo", "notify_settings", "exported_invite", "bot_info", "pinned_msg_id",
    "folder_id", "ttl_period", "theme_emoticon", "requests_pending", "recent_requesters",
    "default_send_as", "available_reactions", "reactions_limit", "stories", "wallpaper",
    "linked_chat_id", "location", "slowmode_seconds", "slowmode_next_send_date",
    "stats_dc", "pts", "call", "groupcall_default_join_as", "participants",
    "hidden_prehistory", "can_set_stickers", "can_set_location", "can_set_username",
    "can_view_participants", "can_view_stats", "can_delete_channel", "antispam",
    "participants_hidden", "view_forum_as_messages", "restricted_sponsored",
    "can_view_stars_revenue", "paid_messages_available", "stargifts_available",
    "birthday", "personal_channel_id", "personal_channel_message", "business_work_hours",
    "business_location", "business_greeting_message", "business_away_message",
    "business_intro", "bot_group_admin_rights", "bot_broadcast_admin_rights",
    "premium_gifts", "stargifts_count", "starref_program", "bot_verification",
    "send_paid_messages_stars", "main_tab",
)


def _full_entity_to_evidence(
    response: Any,
    entity: Any,
    *,
    rpc: str,
    raw_ref: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Project a FullUser/FullChat/FullChannel response without operational peer references."""
    kind = _dialog_entity_kind(entity)
    full_obj = getattr(response, "full_user", None) or getattr(response, "full_chat", None)
    summary: dict[str, Any] = {}
    if full_obj is not None:
        for field in _FULL_ENTITY_SUMMARY_FIELDS:
            value = getattr(full_obj, field, None)
            if value not in (None, "", [], {}):
                summary[field] = _tl_normalized(value)
    related_users = sorted({
        int(getattr(item, "id"))
        for item in (getattr(response, "users", None) or [])
        if getattr(item, "id", None) is not None
    })
    related_chats = sorted({
        int(getattr(item, "id"))
        for item in (getattr(response, "chats", None) or [])
        if getattr(item, "id", None) is not None
    })
    row: dict[str, Any] = {
        "status": "collected",
        "rpc": rpc,
        "entity_type": kind,
        "entity": _entity_summary(entity),
        "full_type": type(full_obj).__name__ if full_obj is not None else "",
        "summary": summary,
        "full": _tl_normalized(full_obj) if full_obj is not None else {},
        "related_user_ids": related_users,
        "related_chat_ids": related_chats,
        "profile_photos": [],
        "errors": [],
    }
    if raw_ref:
        row["raw_ref"] = raw_ref
    return row


def _profile_photo_to_evidence(
    photo: Any,
    *,
    entity_type: str,
    entity_id: Any,
    position: int,
    raw_ref: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create the metadata row paired with a separately hashed avatar file."""
    row: dict[str, Any] = {
        "position": position,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "photo_id": getattr(photo, "id", None),
        "date": _tg_dt(getattr(photo, "date", None)),
        "dc_id": getattr(photo, "dc_id", None),
        "has_video": bool(getattr(photo, "has_video", False)),
        "metadata": _tl_normalized(photo),
    }
    if raw_ref:
        row["raw_ref"] = raw_ref
    return row


def _entity_detail_flat_fields(detail: dict[str, Any] | None) -> dict[str, Any]:
    """Expose frequently used full-entity facts on the dialog row for tables/search."""
    if not isinstance(detail, dict):
        return {}
    summary = detail.get("summary") if isinstance(detail.get("summary"), dict) else {}
    entity = detail.get("entity") if isinstance(detail.get("entity"), dict) else {}
    out: dict[str, Any] = {}
    direct = {
        "about": "about",
        "participants_count": "participants_count",
        "admins_count": "admins_count",
        "kicked_count": "kicked_count",
        "banned_count": "banned_count",
        "online_count": "online_count",
        "linked_chat_id": "linked_chat_id",
        "pinned_msg_id": "pinned_msg_id",
        "ttl_period": "ttl_period",
        "slowmode_seconds": "slowmode_seconds",
        "requests_pending": "requests_pending",
        "common_chats_count": "common_chats_count",
        "birthday": "birthday",
        "business_location": "business_location",
        "business_work_hours": "business_work_hours",
        "location": "location",
        "available_reactions": "available_reactions",
    }
    for src, dst in direct.items():
        value = summary.get(src)
        if value not in (None, "", [], {}):
            out[dst] = value
    for field in ("username", "phone"):
        if entity.get(field) not in (None, ""):
            out[field] = entity.get(field)
    for field in (
        "hidden_prehistory", "participants_hidden", "can_view_participants",
        "can_view_stats", "can_delete_channel", "noforwards",
    ):
        value = summary.get(field)
        if value is not None:
            out[field] = bool(value)
    photos = detail.get("profile_photos")
    if isinstance(photos, list):
        out["profile_photo_count"] = len(photos)
        latest = next((p for p in photos if isinstance(p, dict) and p.get("media_file")), None)
        if latest:
            out["profile_photo"] = latest
    return out


def _compact_entity_detail(detail: Any) -> Any:
    """Drop the large normalized Full* body from list responses; sealed result stays untouched."""
    if not isinstance(detail, dict):
        return detail
    return {
        key: value
        for key, value in detail.items()
        if key != "full"
    }


def _compact_collection_state(state: Any) -> Any:
    if not isinstance(state, dict):
        return state
    return {
        key: value
        for key, value in state.items()
        if key not in {"items", "related_users", "related_chats", "admins"}
    } | {"items": [], "compacted": True}


def _collection_state(*, requested: bool, rpc: str, applicable: bool = True) -> dict[str, Any]:
    """Create an explicit evidence-surface state; an empty list is never treated as proof of absence."""
    if not requested:
        status = "not_requested"
    elif not applicable:
        status = "not_applicable"
    else:
        status = "pending"
    return {
        "requested": bool(requested),
        "applicable": bool(applicable),
        "status": status,
        "rpc": rpc,
        "items": [],
        "count": 0,
        "errors": [],
    }


def _collection_failure(state: dict[str, Any], exc: Exception, *, stage: str) -> dict[str, Any]:
    name = type(exc).__name__
    permission_tokens = (
        "AdminRequired", "Forbidden", "NotParticipant", "PrivacyRestricted",
        "ChatWriteForbidden", "RightForbidden", "UserNotParticipant",
    )
    state["status"] = "permission_denied" if any(token in name for token in permission_tokens) else "error"
    state.setdefault("errors", []).append({
        "stage": stage,
        "error_type": name,
        "error": str(exc)[:300],
    })
    state["count"] = len(state.get("items") or [])
    return state


def _message_media_detail(message: Any) -> dict[str, Any]:
    """Project voice/video/sticker/document attributes without guessing from file extensions."""
    kind = _media_kind(message)
    media = getattr(message, "media", None)
    document = getattr(message, "document", None) or getattr(media, "document", None)
    photo = getattr(message, "photo", None) or getattr(media, "photo", None)
    detail: dict[str, Any] = {
        "kind": kind,
        "media_type": type(media).__name__ if media is not None else "",
        "document_id": getattr(document, "id", None),
        "photo_id": getattr(photo, "id", None),
        "mime_type": getattr(document, "mime_type", None),
        "size": getattr(document, "size", None),
        "dc_id": getattr(document or photo, "dc_id", None),
        "file_name": "",
        "audio": {},
        "video": {},
        "sticker": {},
        "image_size": {},
        "attributes": [],
    }
    for attr in getattr(document, "attributes", None) or []:
        attr_type = type(attr).__name__
        detail["attributes"].append(_tl_normalized(attr))
        if attr_type == "DocumentAttributeFilename":
            detail["file_name"] = str(getattr(attr, "file_name", "") or "")
        elif attr_type == "DocumentAttributeAudio":
            detail["audio"] = {
                "duration": getattr(attr, "duration", None),
                "voice": bool(getattr(attr, "voice", False)),
                "title": getattr(attr, "title", None),
                "performer": getattr(attr, "performer", None),
                "waveform": _tl_normalized(getattr(attr, "waveform", None)),
            }
        elif attr_type == "DocumentAttributeVideo":
            detail["video"] = {
                "duration": getattr(attr, "duration", None),
                "width": getattr(attr, "w", None),
                "height": getattr(attr, "h", None),
                "round_message": bool(getattr(attr, "round_message", False)),
                "supports_streaming": bool(getattr(attr, "supports_streaming", False)),
                "nosound": bool(getattr(attr, "nosound", False)),
                "preload_prefix_size": getattr(attr, "preload_prefix_size", None),
                "video_start_ts": getattr(attr, "video_start_ts", None),
                "video_codec": getattr(attr, "video_codec", None),
            }
        elif attr_type in {"DocumentAttributeSticker", "DocumentAttributeCustomEmoji"}:
            detail["sticker"] = {
                "attribute_type": attr_type,
                "alt": getattr(attr, "alt", None),
                "stickerset": _tl_normalized(getattr(attr, "stickerset", None)),
                "mask": bool(getattr(attr, "mask", False)),
                "mask_coords": _tl_normalized(getattr(attr, "mask_coords", None)),
                "free": bool(getattr(attr, "free", False)),
                "text_color": bool(getattr(attr, "text_color", False)),
            }
        elif attr_type == "DocumentAttributeImageSize":
            detail["image_size"] = {
                "width": getattr(attr, "w", None),
                "height": getattr(attr, "h", None),
            }
    return {key: value for key, value in detail.items() if value not in (None, "", {}, []) or key == "kind"}


def _build_album_groups(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group only the messages actually fixed in this acquisition by Telegram grouped_id."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for message in messages:
        grouped_id = message.get("grouped_id")
        if grouped_id is None:
            continue
        groups.setdefault(str(grouped_id), []).append(message)
    rows: list[dict[str, Any]] = []
    for grouped_id, items in groups.items():
        ordered = sorted(items, key=lambda item: (str(item.get("date") or ""), int(item.get("id") or 0)))
        rows.append({
            "grouped_id": grouped_id,
            "message_ids": [item.get("id") for item in ordered],
            "observed_count": len(ordered),
            "downloaded_count": sum(1 for item in ordered if item.get("media_file")),
            "media_kinds": sorted({str(item.get("media") or item.get("media_detail", {}).get("kind") or "media") for item in ordered}),
            "first_date": ordered[0].get("date") if ordered else "",
            "last_date": ordered[-1].get("date") if ordered else "",
            "boundary_complete": "unknown",
            "boundary_note": "仅证明本次选择范围内观测到的相册成员；Telegram 不提供相册总数，时间/数量边界可能截断相册。",
        })
    return sorted(rows, key=lambda row: (str(row.get("first_date") or ""), str(row.get("grouped_id") or "")))


def _message_to_evidence(message: Any, *, raw_ref: dict[str, Any] | None = None) -> dict[str, Any]:
    """Project one Telegram Message into a rich, backward-compatible evidence row."""
    media = getattr(message, "media", None)
    action = getattr(message, "action", None)
    reply_to = getattr(message, "reply_to", None)
    fwd_from = getattr(message, "fwd_from", None)
    reactions = getattr(message, "reactions", None)
    replies = getattr(message, "replies", None)
    date = getattr(message, "date", None)
    edit_date = getattr(message, "edit_date", None)
    rec: dict[str, Any] = {
        "id": getattr(message, "id", 0),
        "date": date.isoformat() if isinstance(date, datetime) else _tg_dt(date),
        "out": bool(getattr(message, "out", False)),
        "sender_id": getattr(message, "sender_id", None),
        "text": getattr(message, "message", "") or "",
        "media": _media_kind(message),
        "reply_to_msg_id": getattr(reply_to, "reply_to_msg_id", None),
        "edit_date": edit_date.isoformat() if isinstance(edit_date, datetime) else _tg_dt(edit_date),
    }
    if raw_ref:
        rec["raw_ref"] = raw_ref
    if fwd_from is not None:
        rec["forwarded"] = True
        rec["forward_info"] = _tl_normalized(fwd_from)
    if reply_to is not None:
        rec["reply_header"] = _tl_normalized(reply_to)
    if media is not None:
        rec["media_type"] = type(media).__name__
        rec["media_metadata"] = _tl_normalized(media)
        rec["media_detail"] = _message_media_detail(message)
    if action is not None and type(action).__name__ != "MessageActionEmpty":
        rec["service_action_type"] = type(action).__name__
        rec["service_action"] = _tl_normalized(action)
    entities = getattr(message, "entities", None)
    if entities:
        rec["entities"] = _tl_normalized(entities)
    reply_markup = getattr(message, "reply_markup", None)
    if reply_markup is not None:
        rec["reply_markup"] = _tl_normalized(reply_markup)
    if reactions is not None:
        rec["reactions"] = _tl_normalized(reactions)
        rec["reaction_summary"] = _reaction_summary(reactions)
    if replies is not None:
        rec["replies"] = _tl_normalized(replies)
        rec["reply_count"] = int(getattr(replies, "replies", 0) or 0)

    for field in (
        "views", "forwards", "post_author", "grouped_id", "via_bot_id",
        "via_business_bot_id", "ttl_period", "quick_reply_shortcut_id",
        "effect", "from_rank", "from_boosts_applied", "paid_message_stars",
        "schedule_repeat_period",
    ):
        value = getattr(message, field, None)
        if value is not None:
            rec[field] = _tl_normalized(value)
    for field in ("peer_id", "from_id", "saved_peer_id"):
        value = getattr(message, field, None)
        if value is not None:
            rec[field] = _tl_normalized(value)
    for field in ("restriction_reason", "factcheck", "suggested_post", "rich_message"):
        value = getattr(message, field, None)
        if value:
            rec[field] = _tl_normalized(value)

    rec["flags"] = {
        field: bool(getattr(message, field, False))
        for field in (
            "mentioned", "media_unread", "silent", "post", "from_scheduled",
            "pinned", "noforwards", "invert_media", "offline",
        )
    }
    return rec


def _selection_defaults(selection: dict[str, Any] | None) -> dict[str, Any]:
    sel = dict(selection or {})
    out: dict[str, Any] = {
        "include_profile": _as_bool(sel.get("include_profile", True)),
        "include_entity_details": _as_bool(sel.get("include_entity_details", True)),
        "include_profile_photos": _as_bool(sel.get("include_profile_photos", True)),
        "include_contacts": _as_bool(sel.get("include_contacts", True)),
        "include_dialogs": _as_bool(sel.get("include_dialogs", True)),
        "include_messages": _as_bool(sel.get("include_messages", True)),
        "include_group_members": _as_bool(sel.get("include_group_members", True)),
        "include_forum_topics": _as_bool(sel.get("include_forum_topics", True)),
        "include_referenced_messages": _as_bool(sel.get("include_referenced_messages", True)),
        "include_album_groups": _as_bool(sel.get("include_album_groups", True)),
        "include_media_details": _as_bool(sel.get("include_media_details", True)),
        "include_admin_log": _as_bool(sel.get("include_admin_log", False)),
        "include_join_requests": _as_bool(sel.get("include_join_requests", False)),
        "include_invite_history": _as_bool(sel.get("include_invite_history", False)),
        "include_group_member_management": _as_bool(sel.get("include_group_member_management", False)),
        "include_group_calls": _as_bool(sel.get("include_group_calls", False)),
        "include_scheduled_messages": _as_bool(sel.get("include_scheduled_messages", False)),
        "include_drafts": _as_bool(sel.get("include_drafts", False)),
        "include_dialog_folders": _as_bool(sel.get("include_dialog_folders", False)),
        "dialog_limit": _bounded_int(sel.get("dialog_limit"), 0, lo=0, hi=5000, field="dialog_limit"),
        "msg_limit": _bounded_int(sel.get("msg_limit"), 0, lo=0, hi=200000, field="msg_limit"),
        "media_cap": _bounded_int(sel.get("media_cap"), 0, lo=0, hi=200000, field="media_cap"),
        "profile_photo_limit": _bounded_int(sel.get("profile_photo_limit"), 0, lo=0, hi=10000, field="profile_photo_limit"),
        "forum_topic_limit": _bounded_int(sel.get("forum_topic_limit"), 0, lo=0, hi=200000, field="forum_topic_limit"),
        "forum_reply_limit": _bounded_int(sel.get("forum_reply_limit"), 0, lo=0, hi=200000, field="forum_reply_limit"),
        "reference_limit": _bounded_int(sel.get("reference_limit"), 0, lo=0, hi=200000, field="reference_limit"),
        "admin_log_limit": _bounded_int(sel.get("admin_log_limit"), 0, lo=0, hi=200000, field="admin_log_limit"),
        "join_request_limit": _bounded_int(sel.get("join_request_limit"), 0, lo=0, hi=200000, field="join_request_limit"),
        "invite_limit": _bounded_int(sel.get("invite_limit"), 0, lo=0, hi=200000, field="invite_limit"),
        "invite_importer_limit": _bounded_int(sel.get("invite_importer_limit"), 0, lo=0, hi=200000, field="invite_importer_limit"),
        "group_call_participant_limit": _bounded_int(sel.get("group_call_participant_limit"), 0, lo=0, hi=200000, field="group_call_participant_limit"),
        "min_id": _bounded_int(sel.get("min_id"), 0, lo=0, hi=10**12, field="min_id"),
        "dialog_workers": _bounded_int(sel.get("dialog_workers"), 2, lo=1, hi=8, field="dialog_workers"),
        "media_workers": _bounded_int(sel.get("media_workers"), 4, lo=1, hi=16, field="media_workers"),
        "resume_from_cursor": _as_bool(sel.get("resume_from_cursor", False)),
        "update_cursors": _as_bool(sel.get("update_cursors", True)),
        "max_flood_wait_seconds": _bounded_int(sel.get("max_flood_wait_seconds"), 30, lo=0, hi=3600, field="max_flood_wait_seconds"),
        "media_download_timeout_seconds": _bounded_int(sel.get("media_download_timeout_seconds"), 180, lo=30, hi=7200, field="media_download_timeout_seconds"),
        "preview_msg_limit": _bounded_int(sel.get("preview_msg_limit"), 1, lo=1, hi=50, field="preview_msg_limit"),
        "date_from": str(sel.get("date_from") or "").strip(),
        "date_to": str(sel.get("date_to") or "").strip(),
    }
    raw_dialog_types = sel.get("dialog_types", list(_DIALOG_TYPE_LABELS))
    if isinstance(raw_dialog_types, str):
        raw_dialog_types = [x.strip() for x in raw_dialog_types.split(",") if x.strip()]
    dialog_types = []
    for item in raw_dialog_types or []:
        kind = str(item).strip().lower()
        if not kind:
            continue
        if kind not in _ALLOWED_DIALOG_TYPES:
            raise ValueError(f"不支持的会话类型: {kind}")
        if kind not in dialog_types:
            dialog_types.append(kind)
    out["dialog_types"] = dialog_types
    raw_media = sel.get("media_types", ["photo", "video", "voice", "audio", "document", "sticker"])
    if isinstance(raw_media, str):
        raw_media = [x.strip() for x in raw_media.split(",") if x.strip()]
    media = []
    for item in raw_media or []:
        kind = str(item).strip().lower()
        if not kind:
            continue
        if kind not in _ALLOWED_MEDIA_TYPES:
            raise ValueError(f"不支持的媒体类型: {kind}")
        if kind not in media:
            media.append(kind)
    out["media_types"] = media
    raw_dialogs = sel.get("dialog_ids") or []
    if isinstance(raw_dialogs, str):
        raw_dialogs = [x.strip() for x in raw_dialogs.split(",") if x.strip()]
    dialog_ids = []
    for item in raw_dialogs:
        did = _dialog_id_int(item)
        if did not in dialog_ids:
            dialog_ids.append(did)
    out["dialog_ids"] = dialog_ids
    # Dedicated incremental subscriptions keep checkpoints independent of ad-hoc
    # acquisitions (which may have date, media or message-count filters).
    raw_min_ids = sel.get("sync_min_ids", {})
    if not isinstance(raw_min_ids, dict) or len(raw_min_ids) > 20:
        raise ValueError("增量同步游标格式无效")
    out["sync_min_ids"] = {str(_dialog_id_int(k)): _bounded_int(v, 0, lo=0, hi=10**12, field="sync_min_id") for k,v in raw_min_ids.items()}
    raw_max=sel.get('sync_max_ids',{})
    if not isinstance(raw_max,dict) or len(raw_max)>20: raise ValueError('复查上界格式无效')
    out['sync_max_ids']={str(_dialog_id_int(k)):_bounded_int(v,0,lo=0,hi=10**12,field='sync_max_id') for k,v in raw_max.items()}
    out['review_mode']=str(sel.get('review_mode') or '')
    if out['review_mode'] not in ('','history','media_retry','selected'): raise ValueError('复查模式无效')
    mids=sel.get('message_ids',{})
    if not isinstance(mids,dict) or len(mids)>20: raise ValueError('补下载范围无效')
    out['message_ids']={}
    for k,values in mids.items():
        if not isinstance(values,list) or not 1<=len(values)<=500: raise ValueError('每批补下载最多 500 条')
        out['message_ids'][str(_dialog_id_int(k))]=list(dict.fromkeys(_bounded_int(v,1,lo=1,hi=10**12,field='message_id') for v in values))
    context = sel.get('selected_context')
    if context is not None:
        if not isinstance(context,dict) or not isinstance(context.get('focus_ids'),list) or not 1<=len(context['focus_ids'])<=20:
            raise ValueError('重点消息范围无效')
        out['selected_context']={'focus_ids':[_bounded_int(v,1,lo=1,hi=10**12,field='focus_id') for v in context['focus_ids']],
                                'before':_bounded_int(context.get('before'),3,lo=0,hi=10,field='before'),
                                'after':_bounded_int(context.get('after'),3,lo=0,hi=10,field='after')}
    dt_from = _parse_datetime(out["date_from"])
    dt_to = _parse_datetime(out["date_to"])
    if dt_from and dt_to and dt_from > dt_to:
        raise ValueError("date_from 不能晚于 date_to")
    return out


def _selection_media_set(sel: dict[str, Any]) -> set[str]:
    raw = sel.get("media_types") or []
    if isinstance(raw, str):
        raw = [raw]
    return {str(x).lower() for x in raw if str(x).strip()}


def _selection_dialog_type_set(sel: dict[str, Any]) -> set[str]:
    raw = sel.get("dialog_types") or []
    if isinstance(raw, str):
        raw = [raw]
    return {str(x).lower() for x in raw if str(x).strip()}


def _cursor_dialog_key(dialog_id: Any) -> str:
    return str(int(dialog_id))


def _read_account_cursors(entry: dict[str, Any]) -> dict[str, Any]:
    data = _read_json(_account_paths(entry)["cursors"], {})
    if not isinstance(data, dict):
        data = {}
    dialogs = data.get("dialogs")
    if not isinstance(dialogs, dict):
        data["dialogs"] = {}
    return data


def _write_account_cursors(entry: dict[str, Any], cursors: dict[str, Any]) -> None:
    cursors["updated_at"] = _now()
    _write_json_atomic(_account_paths(entry)["cursors"], cursors)


def _cursor_min_id(cursors: dict[str, Any], dialog_id: Any, explicit_min_id: int = 0) -> int:
    cur = ((cursors.get("dialogs") or {}).get(_cursor_dialog_key(dialog_id)) or {})
    try:
        saved = int(cur.get("last_message_id") or 0)
    except (TypeError, ValueError):
        saved = 0
    return max(int(explicit_min_id or 0), saved)


def _update_dialog_cursor(cursors: dict[str, Any], dialog_id: Any, max_message_id: int,
                          acquisition_id: str) -> None:
    if max_message_id <= 0:
        return
    dialogs = cursors.setdefault("dialogs", {})
    key = _cursor_dialog_key(dialog_id)
    old = dialogs.get(key) if isinstance(dialogs.get(key), dict) else {}
    try:
        old_id = int(old.get("last_message_id") or 0)
    except (TypeError, ValueError):
        old_id = 0
    if max_message_id >= old_id:
        dialogs[key] = {
            "last_message_id": max_message_id,
            "updated_at": _now(),
            "acquisition_id": acquisition_id,
        }


def _flood_wait_seconds(exc: Exception) -> int | None:
    seconds = getattr(exc, "seconds", None) or getattr(exc, "value", None)
    if seconds is None and "FloodWait" not in type(exc).__name__:
        return None
    try:
        return max(0, int(seconds or 0))
    except (TypeError, ValueError):
        return 0


def _dialog_type_info(dialog: Any, *, me_id: int | None = None, contact_ids: set[int] | None = None) -> dict[str, Any]:
    """Return deterministic Telegram dialog taxonomy used for filtering and evidence display.

    The classifier only uses observable Telethon dialog/entity attributes. It does not infer
    hidden relationships (for example a discussion group) unless Telegram exposes the relevant
    flag on the current object.
    """
    entity = getattr(dialog, "entity", None) or dialog
    entity_id = getattr(entity, "id", getattr(dialog, "id", None))
    cls_name = type(entity).__name__.lower()
    tags: list[str] = []

    if "encryptedchat" in cls_name or getattr(dialog, "is_secret", False):
        tags.append("secret_chat")
    if (me_id is not None and entity_id == me_id) or getattr(entity, "self", False) or getattr(entity, "is_self", False):
        tags.append("saved_messages")
    if entity_id == 777000 or getattr(entity, "support", False):
        tags.append("service_notifications")
    if getattr(entity, "bot", False):
        tags.append("bot")

    flagged = any(bool(getattr(entity, attr, False)) for attr in ("deleted", "restricted", "scam", "fake"))
    if flagged:
        tags.append("private_flagged")

    is_channel = bool(getattr(dialog, "is_channel", False))
    is_group = bool(getattr(dialog, "is_group", False))
    is_user = bool(getattr(dialog, "is_user", False)) or cls_name == "user"
    is_broadcast = bool(getattr(entity, "broadcast", False))
    is_megagroup = bool(getattr(entity, "megagroup", False))
    is_forum = bool(getattr(entity, "forum", False))
    has_username = bool(getattr(entity, "username", None))
    linked_chat_id = getattr(entity, "linked_chat_id", None) or getattr(dialog, "linked_chat_id", None)

    if is_forum:
        tags.append("group_forum")
    elif is_group and is_megagroup:
        tags.append("group_super")
    elif is_group and not is_channel:
        tags.append("group_basic")
    elif is_group and is_channel:
        tags.append("group_super")

    if is_broadcast:
        tags.append("channel_public" if has_username else "channel_private")
    elif is_channel and not is_group:
        tags.append("channel_public" if has_username else "channel_private")

    if linked_chat_id:
        tags.append("linked_discussion")

    if is_user and "saved_messages" not in tags and "service_notifications" not in tags and "bot" not in tags:
        is_contact = bool(getattr(entity, "contact", False)) or (entity_id in (contact_ids or set()))
        tags.append("private_contact" if is_contact else "private_non_contact")

    if not tags:
        tags.append("private_non_contact" if not is_group and not is_channel else "group_basic")

    primary_priority = [
        "saved_messages", "service_notifications", "secret_chat", "bot", "private_flagged",
        "private_contact", "private_non_contact", "group_forum", "group_super", "group_basic",
        "channel_public", "channel_private", "linked_discussion",
    ]
    ordered = [x for x in primary_priority if x in tags]
    ordered += [x for x in _DIALOG_TYPE_LABELS if x in tags and x not in ordered]
    primary = ordered[0] if ordered else tags[0]
    return {
        "type": primary,
        "label": _DIALOG_TYPE_LABELS.get(primary, primary),
        "tags": ordered or tags,
        "tag_labels": [_DIALOG_TYPE_LABELS.get(x, x) for x in (ordered or tags)],
    }


async def _preview_dialogs(name: str, selection: dict[str, Any] | None = None) -> dict[str, Any]:
    from telethon.tl.functions.contacts import GetContactsRequest

    entry = _account_entry(name)
    sel = _selection_defaults(selection)
    client = _telethon_client(entry)
    await client.connect()
    started = time.monotonic()
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("会话未授权(密钥失效或未验证)")
        dialog_type_filter = _selection_dialog_type_set(sel)
        dialog_ids = set(sel.get("dialog_ids") or [])
        dialog_limit = _telethon_limit(sel.get("dialog_limit"))
        date_from = _parse_datetime(sel.get("date_from"))
        date_to = _parse_datetime(sel.get("date_to"))
        preview_msg_limit = int(sel.get("preview_msg_limit") or 1)

        me = await client.get_me()
        me_id = getattr(me, "id", None)
        contact_ids: set[int] = set()
        try:
            cs = await client(GetContactsRequest(hash=0))
            for u in cs.users:
                contact_ids.add(int(u.id))
        except Exception:
            contact_ids = set()

        rows: list[dict[str, Any]] = []
        scanned = 0
        matched = 0
        errors: list[dict[str, Any]] = []
        async for d in client.iter_dialogs(limit=dialog_limit):
            scanned += 1
            if dialog_ids and int(d.id) not in dialog_ids:
                continue
            type_info = _dialog_type_info(d, me_id=me_id, contact_ids=contact_ids)
            if not dialog_type_filter:
                continue
            if not any(t in dialog_type_filter for t in type_info.get("tags", [])):
                continue

            samples: list[dict[str, Any]] = []
            has_messages_in_range = not (date_from or date_to)
            latest_message_id = 0
            latest_date = ""
            latest_text = ""
            try:
                if date_from or date_to:
                    kwargs: dict[str, Any] = {"limit": preview_msg_limit}
                    if date_to:
                        kwargs["offset_date"] = date_to
                    async for m in client.iter_messages(d.id, **kwargs):
                        md = _message_datetime(getattr(m, "date", None))
                        if md:
                            if date_to and md > date_to:
                                continue
                            if date_from and md < date_from:
                                continue
                        has_messages_in_range = True
                        latest_message_id = max(latest_message_id, int(getattr(m, "id", 0) or 0))
                        latest_date = getattr(m, "date", None).isoformat() if getattr(m, "date", None) else ""
                        latest_text = (getattr(m, "message", "") or "")[:180]
                        samples.append({
                            "id": getattr(m, "id", 0),
                            "date": latest_date,
                            "sender_id": getattr(m, "sender_id", None),
                            "text": latest_text,
                            "media": _media_kind(m),
                        })
                        break
                else:
                    msg = getattr(d, "message", None)
                    if msg is not None:
                        latest_message_id = int(getattr(msg, "id", 0) or 0)
                        latest_date = getattr(msg, "date", None).isoformat() if getattr(msg, "date", None) else ""
                        latest_text = (getattr(msg, "message", "") or "")[:180]
                        if latest_message_id or latest_date or latest_text:
                            samples.append({
                                "id": latest_message_id,
                                "date": latest_date,
                                "sender_id": getattr(msg, "sender_id", None),
                                "text": latest_text,
                                "media": _media_kind(msg),
                            })
            except Exception as exc:
                fw = _flood_wait_seconds(exc)
                errors.append({"dialog_id": int(d.id), "stage": "preview_messages",
                               "flood_wait_seconds": fw, "error": str(exc)[:200]})

            if not has_messages_in_range:
                continue
            matched += 1
            rows.append({
                "id": int(d.id),
                "name": d.name or str(d.id),
                "unread": getattr(d, "unread_count", 0),
                "is_group": bool(getattr(d, "is_group", False)),
                "is_channel": bool(getattr(d, "is_channel", False)),
                "dialog_type": type_info["type"],
                "dialog_type_label": type_info["label"],
                "dialog_type_tags": type_info["tags"],
                "dialog_type_tag_labels": type_info["tag_labels"],
                "has_messages_in_range": has_messages_in_range,
                "latest_message_id": latest_message_id,
                "latest_date": latest_date,
                "latest_text": latest_text,
                "samples": samples,
            })

        rows.sort(key=lambda x: (x.get("latest_date") or "", abs(int(x.get("id") or 0))), reverse=True)
        return {
            "name": name,
            "account_id": entry.get("account_id"),
            "case_id": entry.get("case_id"),
            "selection": sel,
            "scanned": scanned,
            "matched": matched,
            "dialogs": rows,
            "errors": errors,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "note": "预览只用于范围选择，不写入正式 acquisition。",
        }
    finally:
        await client.disconnect()


class AcquisitionCancelled(RuntimeError):
    pass


_ACTIVE_JOB_STATUSES = {"queued", "running"}


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    """Return the JSON-safe/public representation of an in-memory job."""
    public = {k: v for k, v in job.items() if not k.startswith("_")}
    if public.get('account_id'):
        public['name'] = public['account_id']
        owner = next((e for e in _registry().values() if e.get('account_id') == public['account_id']), {})
        public['display_name'] = owner.get('display_name') or owner.get('meta', {}).get('name') or owner.get('name') or public['account_id']
    started_ts = _parse_epoch(public.get("started_at") or public.get("created_at"))
    if started_ts:
        end_ts = _parse_epoch(public.get("finished_at") or (public.get("updated_at") if public.get("status") not in _ACTIVE_JOB_STATUSES else ""))
        if not end_ts and public.get("status") in _ACTIVE_JOB_STATUSES:
            end_ts = time.time()
        if end_ts:
            public["elapsed_seconds"] = max(0, round(end_ts - started_ts, 1))
    return public


def _stale_disk_job(data: dict[str, Any], path: str = "") -> dict[str, Any]:
    if data.get("status") not in _ACTIVE_JOB_STATUSES:
        return _public_job(data)
    out = dict(data)
    out["status"] = "error"
    out["phase"] = "stale"
    out["error"] = out.get("error") or "任务进程已不存在（服务重启或旧版本崩溃），请重新发起采集"
    out["updated_at"] = _now()
    out["progress"] = {"done": 0, "total": 0, "percent": 0.0, "label": "任务已失效"}
    if path:
        _write_json_atomic(path, out)
    return out


def _update_job(job_id: str, **patch: Any) -> dict[str, Any]:
    with _JOB_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return {}
        status = str(patch.get("status") or job.get("status") or "")
        if status == "running" and not job.get("started_at") and not patch.get("started_at"):
            patch["started_at"] = _now()
        if status in {"done", "error", "cancelled", "missing"} and not job.get("finished_at") and not patch.get("finished_at"):
            patch["finished_at"] = _now()
        job.update(patch)
        job["updated_at"] = _now()
        public = _public_job(job)
        _write_json_atomic(os.path.join(_JOB_DIR, f"{job_id}.json"), public)
        return public


def _new_job(name: str, selection: dict[str, Any]) -> dict[str, Any]:
    job_id = uuid.uuid4().hex
    job = {
        "job_id": job_id,
        "name": name,
        "account_id": (_registry().get(name) or {}).get("account_id", ""),
        "case_id": (_registry().get(name) or {}).get("case_id", ""),
        "selection": selection,
        "status": "queued",
        "phase": "queued",
        "progress": {"done": 0, "total": 0, "percent": 0.0, "label": "等待启动"},
        "created_at": _now(),
        "started_at": "",
        "finished_at": "",
        "elapsed_seconds": 0,
        "updated_at": _now(),
        "result": None,
        "error": "",
        "cancel_requested": False,
        "acquisition_id": "",
    }
    with _JOB_LOCK:
        _JOBS[job_id] = job
    _write_json_atomic(os.path.join(_JOB_DIR, f"{job_id}.json"), job)
    return job


_ACTIVE_JOB_STATUSES = {"queued", "running"}


def _active_job_for_account(account_id: str) -> dict[str, Any] | None:
    if not account_id:
        return None
    with _JOB_LOCK:
        for job in _JOBS.values():
            if str(job.get("account_id") or "") != account_id:
                continue
            if str(job.get("status") or "") in _ACTIVE_JOB_STATUSES:
                return _public_job(job)
    return None


def _job_cancel_event(job_id: str) -> threading.Event:
    with _JOB_LOCK:
        job = _JOBS.setdefault(job_id, {})
        ev = job.get("_cancel_event")
        if not isinstance(ev, threading.Event):
            ev = threading.Event()
            job["_cancel_event"] = ev
        return ev


def start_acquisition(name: str, selection: dict[str, Any] | None = None, *, managed_by: str = '') -> dict[str, Any]:
    selection = _selection_defaults(selection)
    entry = _account_entry(name)  # ensure exists
    name = entry['name']
    from .account_isolation import require_link, identity_owner
    require_link(entry)
    if identity_owner(entry).get('status') == 'revoked': raise ValueError('账号凭据已移除，请先重新授权')
    with _JOB_LOCK:
        active = _active_job_for_account(str(entry.get("account_id") or ""))
        if active:
            out = dict(active)
            out["duplicate_of"] = active.get("job_id")
            out["message"] = "该 Telegram 账号已有采集任务进行中，已返回现有任务，未重复启动。"
            return out
        job = _new_job(name, selection)
        if managed_by: _update_job(job['job_id'],managed_by=managed_by)
    cancel_event = _job_cancel_event(job["job_id"])

    def runner():
        try:
            async def scheduled():
                from .task_scheduler import lease
                def waiting(reason):
                    _update_job(job['job_id'],status='queued',phase='queued',wait_reason=reason,
                                progress={'done':0,'total':0,'percent':0,'label':reason})
                async with lease(entry,cancel=cancel_event,on_wait=waiting,job_id=job['job_id']):
                    _update_job(job['job_id'],status='running',phase='connecting',wait_reason='',
                                progress={'done':0,'total':0,'percent':0,'label':'连接 Telegram'})
                    return await _acquire(name,selection,job['job_id'],cancel_event)
            result = asyncio.run(scheduled())
            _update_job(job["job_id"], status=result.get("status", "done"),
                        phase="sealed", progress=result.get("progress", {}), result=result,
                        acquisition_id=result.get("acquisition_id", ""))
        except AcquisitionCancelled as exc:
            _update_job(job["job_id"], status="cancelled", phase="cancelled",
                        error=str(exc), wait_reason='', progress=_JOBS.get(job["job_id"], {}).get("progress", {}),
                        result=_JOBS.get(job["job_id"], {}).get("result"))
        except Exception as exc:
            _update_job(job["job_id"], status="error", phase="error", wait_reason='', error=str(exc),error_type=type(exc).__name__)

    threading.Thread(target=runner, daemon=True).start()
    return get_job(job["job_id"])


def cancel_acquisition(job_id: str) -> dict[str, Any]:
    ev = _job_cancel_event(job_id)
    ev.set()
    with _JOB_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return {"ok": False, "error": "job not found"}
        job["cancel_requested"] = True
        _write_json_atomic(os.path.join(_JOB_DIR, f"{job_id}.json"), _public_job(job))
        return get_job(job_id)


def get_job(job_id: str) -> dict[str, Any]:
    with _JOB_LOCK:
        job = _JOBS.get(job_id)
    if job:
        return _public_job(job)
    path = os.path.join(_JOB_DIR, f"{job_id}.json")
    data = _read_json(path, {})
    if isinstance(data, dict):
        data = _stale_disk_job(data, path)
    return data if isinstance(data, dict) else {"job_id": job_id, "status": "missing"}


def list_jobs(name: str | None = None) -> list[dict[str, Any]]:
    _ensure_dir(_JOB_DIR)
    jobs = []
    for path in sorted(glob.glob(os.path.join(_JOB_DIR, "*.json")), reverse=True):
        data = _read_json(path, {})
        if not isinstance(data, dict):
            continue
        scope = os.environ.get('PACKAGETRACE_TG_ACCOUNT_ID')
        if scope and data.get('account_id') != scope:
            continue
        if name and data.get('account_id') != (_account_entry(name)).get('account_id'):
            continue
        job_id = str(data.get("job_id") or "")
        with _JOB_LOCK:
            live = _JOBS.get(job_id)
        if live:
            data = _public_job(live)
        else:
            data = _stale_disk_job(data, path)
        if name and data.get("account_id") != (_registry().get(name) or {}).get('account_id'):
            continue
        jobs.append(data)
    return jobs


def _progress_update(job_id: str, phase: str, done: int, total: int, label: str) -> None:
    percent = 0.0 if total <= 0 else round(min(1.0, done / max(total, 1)) * 100, 1)
    _update_job(job_id, phase=phase,
                progress={"done": done, "total": total, "percent": percent, "label": label})


def _dialog_sort_key(row: dict[str, Any]) -> tuple[str, int, str]:
    msgs = row.get("messages") or []
    latest_date = ""
    latest_id = 0
    for m in msgs:
        latest_date = max(latest_date, str(m.get("date") or ""))
        try:
            latest_id = max(latest_id, int(m.get("id") or 0))
        except (TypeError, ValueError):
            pass
    return (latest_date, latest_id, str(row.get("name") or ""))


def _seal_acquisition(entry: dict[str, Any], request: dict[str, Any], out: dict[str, Any],
                      paths: dict[str, str], stamp: str) -> dict[str, Any]:
    # Wall-clock seconds (or a clock correction) cannot order two observations.
    # The account worker serializes acquisition, and the counter survives restarts.
    current=_registry().get(entry['name'],{})
    sequence=max(int(current.get('seal_sequence') or 0),int(entry.get('seal_sequence') or 0))+1
    entry['seal_sequence']=sequence
    out['seal_sequence']=sequence
    acq_root = paths["acq_root"]
    media_dir = paths["media_dir"]
    progress_path = paths["progress"]
    request_path = paths["request"]
    result_path = paths["result"]
    view_md_path = paths["view_md"]
    view_html_path = paths["view_html"]
    manifest_path = paths["manifest"]

    out.setdefault("finished_at", _now())
    out.setdefault("errors", [])
    out.setdefault("me_full", {})
    out.setdefault("dialogs", [])
    out.setdefault("contacts", [])
    out.setdefault("saved_contacts", [])
    out.setdefault("frequent_contacts", [])
    out.setdefault("group_members", [])
    out.setdefault("sessions", [])
    out.setdefault("contact_summary", {})
    out.setdefault("drafts", _collection_state(requested=False, rpc="messages.GetAllDrafts"))
    out.setdefault("dialog_folders", _collection_state(requested=False, rpc="messages.GetDialogFilters + dialogs folder_id/pinned projection"))
    out.setdefault("media", {"downloaded": 0, "skipped": 0, "errors": 0})
    out.setdefault("profile_photos", {"metadata": 0, "downloaded": 0, "errors": 0})
    total_media = sum(1 for dlg in out["dialogs"] for m in dlg.get("messages", []) if m.get("media_file"))
    dialog_type_counts: dict[str, int] = {}
    for dlg in out["dialogs"]:
        for tag in dlg.get("dialog_type_tags") or [dlg.get("dialog_type") or "unknown"]:
            dialog_type_counts[str(tag)] = dialog_type_counts.get(str(tag), 0) + 1
    saved_count = int((out.get("contact_summary") or {}).get("saved_count") or 0)
    saved_contacts_count = len(out.get("saved_contacts") or [])
    tg_contacts_count = len(out.get("contacts") or [])
    desktop_contacts_count = max(saved_count, saved_contacts_count, tg_contacts_count)
    entity_details: list[dict[str, Any]] = []
    if isinstance(out.get("me_full"), dict) and out["me_full"]:
        entity_details.append(out["me_full"])
    entity_details.extend(
        dlg["entity_detail"]
        for dlg in out["dialogs"]
        if isinstance(dlg.get("entity_detail"), dict) and dlg["entity_detail"]
    )
    unique_entities: dict[tuple[str, str], dict[str, Any]] = {}
    for detail in entity_details:
        entity = detail.get("entity") if isinstance(detail.get("entity"), dict) else {}
        key = (str(detail.get("entity_type") or entity.get("entity_type") or "unknown"), str(entity.get("id") or ""))
        unique_entities[key] = detail
    entity_type_counts: dict[str, int] = {}
    full_entity_collected = 0
    unique_profile_photos: dict[tuple[str, str, str], dict[str, Any]] = {}
    for key, detail in unique_entities.items():
        kind = key[0]
        entity_type_counts[kind] = entity_type_counts.get(kind, 0) + 1
        if detail.get("status") == "collected":
            full_entity_collected += 1
        for photo in detail.get("profile_photos") or []:
            if not isinstance(photo, dict):
                continue
            photo_key = (
                str(photo.get("entity_type") or kind),
                str(photo.get("entity_id") or key[1]),
                str(photo.get("photo_id") if photo.get("photo_id") is not None else photo.get("position")),
            )
            unique_profile_photos[photo_key] = photo
    profile_photo_files = sum(1 for p in unique_profile_photos.values() if p.get("media_file"))
    profile_photo_failures = sum(1 for p in unique_profile_photos.values() if p.get("media_error"))
    forum_topics_count = sum(int((dlg.get("forum_topics") or {}).get("count") or 0) for dlg in out["dialogs"])
    forum_replies_count = sum(int((dlg.get("forum_topics") or {}).get("reply_count") or 0) for dlg in out["dialogs"])
    referenced_messages_count = sum(int((dlg.get("referenced_messages") or {}).get("count") or 0) for dlg in out["dialogs"])
    album_groups_count = sum(len(dlg.get("album_groups") or []) for dlg in out["dialogs"])
    admin_log_events_count = sum(int((dlg.get("admin_log") or {}).get("count") or 0) for dlg in out["dialogs"])
    join_requests_count = sum(int((dlg.get("join_requests") or {}).get("count") or 0) for dlg in out["dialogs"])
    invite_links_count = sum(int((dlg.get("invite_history") or {}).get("count") or 0) for dlg in out["dialogs"])
    invite_usage_count = sum(int((dlg.get("invite_history") or {}).get("usage_count") or 0) for dlg in out["dialogs"])
    managed_members_count = sum(int((dlg.get("member_management") or {}).get("count") or 0) for dlg in out["dialogs"])
    group_call_participants_count = sum(int((dlg.get("group_call") or {}).get("count") or 0) for dlg in out["dialogs"])
    scheduled_messages_count = sum(int((dlg.get("scheduled_messages") or {}).get("count") or 0) for dlg in out["dialogs"])
    out["stats"] = {
        "dialogs": len(out["dialogs"]),
        "messages": sum(len(dlg.get("messages", [])) for dlg in out["dialogs"]),
        "media": total_media,
        "contacts": desktop_contacts_count,
        "telegram_contacts": tg_contacts_count,
        "saved_contacts": saved_contacts_count,
        "frequent_contacts": len(out.get("frequent_contacts") or []),
        "group_members": len(out.get("group_members") or []),
        "sessions": len(out.get("sessions") or []),
        "entity_details": len(unique_entities),
        "full_entity_collected": full_entity_collected,
        "full_entity_types": entity_type_counts,
        "profile_photo_metadata": len(unique_profile_photos),
        "profile_photo_files": profile_photo_files,
        "profile_photo_failures": profile_photo_failures,
        "forum_topics": forum_topics_count,
        "forum_replies": forum_replies_count,
        "referenced_messages": referenced_messages_count,
        "album_groups": album_groups_count,
        "admin_log_events": admin_log_events_count,
        "join_requests": join_requests_count,
        "invite_links": invite_links_count,
        "invite_usage": invite_usage_count,
        "managed_members": managed_members_count,
        "group_call_participants": group_call_participants_count,
        "scheduled_messages": scheduled_messages_count,
        "drafts": int((out.get("drafts") or {}).get("count") or 0),
        "dialog_folders": int((out.get("dialog_folders") or {}).get("count") or 0),
        "dialog_types": dialog_type_counts,
    }
    out.setdefault("progress", {"phase": out.get("status", "done"), "done": out["stats"]["dialogs"],
                                "total": out["stats"]["dialogs"], "percent": 100.0,
                                "label": "已封存"})
    _write_json_atomic(request_path, request)
    _write_json_atomic(progress_path, out["progress"])
    from .tg_quality import quality, VERSION
    assessment=quality(entry,out)
    out['quality']={k:v for k,v in assessment.items() if k not in ('dialogs','observations','errors')}
    out['tool_version']=VERSION
    quality_path=os.path.join(acq_root,'quality.json')
    _write_json_atomic(quality_path,assessment)
    _write_json_atomic(result_path, out)
    _write_text_atomic(view_md_path, _render_view_md(out, stamp))
    _write_text_atomic(view_html_path, _render_view_html(out, stamp))

    manifest_files = {
        'quality.json': _sha256_file(quality_path),
        "request.json": _sha256_file(request_path),
        "progress.json": _sha256_file(progress_path),
        "result.json": _sha256_file(result_path),
        "view.md": _sha256_file(view_md_path),
        "view.html": _sha256_file(view_html_path),
    }
    for evidence_dir in (media_dir, paths.get("raw_dir") or os.path.join(acq_root, "raw")):
        if not os.path.isdir(evidence_dir):
            continue
        for root, _dirs, files in os.walk(evidence_dir):
            for fn in files:
                fp = os.path.join(root, fn)
                manifest_files[os.path.relpath(fp, acq_root).replace("\\", "/")] = _sha256_file(fp)
    manifest = {
        'tool_version': VERSION,
        'quality': out['quality'],
        "schema_version": 3,
        "kind": "telegram_acquisition",
        "account": out["account"],
        "acquisition_id": out["acquisition_id"],
        "created_at": out["created_at"],
        "finished_at": out["finished_at"],
        "status": out["status"],
        "selection": out["selection"],
        "progress": out["progress"],
        "concurrency": out.get("concurrency", {}),
        "cursors": out.get("cursors", {}),
        "throttle": out.get("throttle", {}),
        "stats": out["stats"],
        "contact_summary": out.get("contact_summary", {}),
        "raw_capture": out.get("raw_capture", {}),
        "errors": out.get("errors", []),
        "files": manifest_files,
    }
    _write_json_atomic(manifest_path, manifest)
    sig = sign_file(manifest_path)
    sig_path = os.path.join(acq_root, "signature.json")
    _write_json_atomic(sig_path, sig)
    hash_lines = [f"{h}  {rel}" for rel, h in sorted(manifest_files.items())]
    hash_lines.append(f"{_sha256_file(manifest_path)}  manifest.json")
    hash_lines.append(f"{_sha256_file(sig_path)}  signature.json")
    _write_text_atomic(os.path.join(acq_root, "MANIFEST.sha256"), "\n".join(hash_lines) + "\n")

    row = {
        'quality': out['quality'],
        'seal_sequence':sequence,
        "acquisition_id": out["acquisition_id"],
        "status": out["status"],
        "created_at": out["created_at"],
        "finished_at": out["finished_at"],
        "selection": out["selection"],
        "dialogs": out["stats"]["dialogs"],
        "messages": out["stats"]["messages"],
        "media": out["stats"]["media"],
        "profile_photos": out["stats"].get("profile_photo_files", 0),
        "entity_details": out["stats"].get("full_entity_collected", 0),
        "group_members": out["stats"].get("group_members", 0),
        "raw_records": int((out.get("raw_capture") or {}).get("records") or 0),
        "raw_capture": out.get("raw_capture", {}),
        "errors": len(out.get("errors", [])),
        "root": _archive_relative(acq_root),
        "request": _archive_relative(request_path),
        "result": _archive_relative(result_path),
        "manifest": _archive_relative(manifest_path),
        "view_md": _archive_relative(view_md_path),
        "view_html": _archive_relative(view_html_path),
        "signature": _archive_relative(sig_path),
    }
    rows = [x for x in entry.get("acquisitions", []) if x.get("acquisition_id") != row["acquisition_id"]]
    rows.append(row)
    entry["acquisitions"] = rows
    entry["updated_at"] = _now()
    _write_json_atomic(_account_paths(entry)["account_json"], entry)
    _update_account(entry["name"], entry)
    # The index is derived. A failed refresh must never invalidate a sealed batch.
    from . import message_index
    try:message_index.ingest_file(entry,'batch',out['acquisition_id'],Path(result_path))
    except Exception as exc:
        message_index.note_error(entry)
        import logging
        logging.getLogger(__name__).warning('本地检索索引待重建: %s', type(exc).__name__)
    return {
        "acquisition_id": out["acquisition_id"],
        "status": out["status"],
        "progress": out["progress"],
        "request": request,
        "result": out,
        "acquisition_root": _archive_relative(acq_root),
        "manifest": _archive_relative(manifest_path),
    }


async def _acquire(name: str, selection: dict[str, Any], job_id: str,
                   cancel_event: threading.Event) -> dict[str, Any]:
    from telethon.tl.functions.account import GetAuthorizationsRequest
    from telethon.tl.functions.channels import GetAdminLogRequest, GetFullChannelRequest
    from telethon.tl.functions.contacts import GetContactsRequest, GetSavedRequest, GetTopPeersRequest
    from telethon.tl.functions.messages import (
        GetAdminsWithInvitesRequest, GetAllDraftsRequest, GetChatInviteImportersRequest,
        GetDialogFiltersRequest, GetExportedChatInvitesRequest, GetForumTopicsRequest,
        GetFullChatRequest, GetScheduledHistoryRequest,
    )
    from telethon.tl.functions.phone import GetGroupCallRequest, GetGroupParticipantsRequest
    from telethon.tl.types import (
        ChannelParticipantsAdmins, ChannelParticipantsBanned, ChannelParticipantsKicked,
        InputUserEmpty,
    )
    from telethon import utils as telethon_utils
    from telethon.tl.functions.users import GetFullUserRequest

    entry = _account_entry(name)
    account_paths = _account_paths(entry)
    session_path = account_paths["session"]
    client = _telethon_client(entry)
    raw_recorder: _RawTLRecorder | None = None
    await client.connect()
    try:
        if cancel_event.is_set():
            raise AcquisitionCancelled("取证任务已取消")
        if not await client.is_user_authorized():
            raise RuntimeError("会话未授权(密钥失效或未验证)")

        sel = _selection_defaults(selection)
        from .storage_policy import Budget
        media_budget = Budget(entry)
        sel['storage_policy'] = media_budget.policy
        sel['requested_media_types'] = list(sel['media_types'])
        sel['media_types'] = [kind for kind in sel['media_types'] if kind in media_budget.policy['media_types']]
        prior_media={}
        if sel.get('review_mode'):
            try:
                prior_media={(int(d['id']),int(m['id'])):m for d in acquisition_data(name).get('dialogs',[]) for m in d.get('messages',[]) if m.get('media_file')}
            except FileNotFoundError: pass
        media_types = _selection_media_set(sel)
        dialog_type_filter = _selection_dialog_type_set(sel)
        dialog_ids = set(sel.get("dialog_ids") or [])
        media_cap = int(sel.get("media_cap") or 0)
        profile_photo_limit = _telethon_limit(sel.get("profile_photo_limit"))
        forum_topic_limit = int(sel.get("forum_topic_limit") or 0)
        forum_reply_limit = _telethon_limit(sel.get("forum_reply_limit"))
        reference_limit = int(sel.get("reference_limit") or 0)
        admin_log_limit = int(sel.get("admin_log_limit") or 0)
        join_request_limit = int(sel.get("join_request_limit") or 0)
        invite_limit = int(sel.get("invite_limit") or 0)
        invite_importer_limit = int(sel.get("invite_importer_limit") or 0)
        group_call_participant_limit = int(sel.get("group_call_participant_limit") or 0)
        dialog_limit = _telethon_limit(sel.get("dialog_limit"))
        msg_limit = _telethon_limit(sel.get("msg_limit"))
        dialog_workers = int(sel.get("dialog_workers") or 1)
        media_workers = int(sel.get("media_workers") or 1)
        resume_from_cursor = bool(sel.get("resume_from_cursor"))
        update_cursors = bool(sel.get("update_cursors"))
        max_flood_wait_seconds = int(sel.get("max_flood_wait_seconds") or 0)
        client.flood_sleep_threshold = max_flood_wait_seconds
        media_download_timeout_seconds = int(sel.get("media_download_timeout_seconds") or 180)
        date_from = _parse_datetime(sel.get("date_from"))
        date_to = _parse_datetime(sel.get("date_to"))
        stamp = _now_stamp()
        acquisition_id = uuid.uuid4().hex
        started_monotonic = time.monotonic()
        cursors = _read_account_cursors(entry)
        acq_root = os.path.join(account_paths["acquisitions"], acquisition_id)
        media_dir = os.path.join(acq_root, "media")
        _ensure_dir(media_dir)
        paths = {
            "acq_root": acq_root,
            "media_dir": media_dir,
            "raw_dir": os.path.join(acq_root, "raw"),
            "progress": os.path.join(acq_root, "progress.json"),
            "request": os.path.join(acq_root, "request.json"),
            "result": os.path.join(acq_root, "result.json"),
            "view_md": os.path.join(acq_root, "view.md"),
            "view_html": os.path.join(acq_root, "view.html"),
            "manifest": os.path.join(acq_root, "manifest.json"),
        }
        raw_recorder = _RawTLRecorder(acq_root, acquisition_id)

        request = {
            "name": name,
            "account_id": entry.get("account_id"),
            "case_id": entry.get("case_id"),
            "created_at": _now(),
            "selection": sel,
            "session": _archive_relative(session_path) if os.path.exists(session_path) else session_path,
            "raw_capture": {
                "enabled": True,
                "schema_version": 1,
                "format": "telegram_tl_jsonl",
                "tl_layer": raw_recorder.layer,
                "path": "raw/tl_objects.jsonl",
                "payload_origin": "telethon_object_reserialization",
                "network_transport_captured": False,
            },
        }
        _write_json_atomic(paths["request"], request)

        out: dict[str, Any] = {
            "account": {
                "name": name,
                "account_id": entry.get("account_id"),
                "case_id": entry.get("case_id"),
                "session": _archive_relative(session_path),
            },
            "selection": sel,
            "status": "running",
            "acquisition_id": acquisition_id,
            "created_at": _now(),
            "finished_at": "",
            "me": {},
            "me_full": {},
            "contacts": [],
            "saved_contacts": [],
            "frequent_contacts": [],
            "group_members": [],
            "sessions": [],
            "contact_summary": {},
            "drafts": _collection_state(
                requested=bool(sel.get("include_drafts")),
                rpc="messages.GetAllDrafts",
            ),
            "dialog_folders": _collection_state(
                requested=bool(sel.get("include_dialog_folders")),
                rpc="messages.GetDialogFilters + dialogs folder_id/pinned projection",
            ),
            "dialogs": [],
            "stats": {},
            "progress": {"phase": "connecting", "done": 0, "total": 0, "percent": 0.0, "label": "连接 Telegram"},
            "media": {"downloaded": 0, "skipped": 0, "errors": 0},
            "profile_photos": {"metadata": 0, "downloaded": 0, "errors": 0},
            "concurrency": {
                "mode": "single_session_async",
                "dialog_workers": dialog_workers,
                "media_workers": media_workers,
                "media_cap": media_cap,
                "max_flood_wait_seconds": max_flood_wait_seconds,
                "media_download_timeout_seconds": media_download_timeout_seconds,
            },
            "cursors": {
                "resume_from_cursor": resume_from_cursor,
                "update_cursors": update_cursors,
                "source": _archive_relative(_account_paths(entry)['cursors']),
            },
            "throttle": {"events": 0, "last": None, "items": []},
            "raw_capture": request["raw_capture"],
            "errors": [],
        }

        def check_cancel() -> None:
            if cancel_event.is_set():
                raise AcquisitionCancelled("取证任务已取消")

        def seal(status: str, label: str) -> dict[str, Any]:
            if raw_recorder is not None:
                raw_recorder.close()
                out["raw_capture"] = raw_recorder.summary()
                if raw_recorder.errors:
                    out["errors"].append({
                        "stage": "raw_tl_capture",
                        "error": "原始TL对象固定存在失败记录",
                        "details": list(raw_recorder.errors),
                    })
            out["dialogs"].sort(key=_dialog_sort_key, reverse=True)
            out["finished_at"] = _now()
            out["status"] = status
            out["media"] = {"downloaded": dl_new, "skipped": dl_skip, "errors": out["media"]["errors"]}
            out["profile_photos"] = {
                "metadata": profile_photo_metadata,
                "downloaded": profile_photo_downloaded,
                "errors": profile_photo_errors,
            }
            out["concurrency"]["elapsed_seconds"] = round(time.monotonic() - started_monotonic, 3)
            out["concurrency"]["media_reserved"] = media_reserved
            out["cursors"]["updated"] = cursor_updates
            out["progress"] = {
                "phase": status,
                "done": dialogs_done,
                "total": total_dialogs,
                "percent": 100.0 if status == "done" else round(min(1.0, dialogs_done / max(total_dialogs, 1)) * 100, 1),
                "label": label,
                "dialogs_done": dialogs_done,
                "messages": new_msgs,
                "media": dl_new,
                "profile_photos": profile_photo_downloaded,
            }
            return _seal_acquisition(entry, request, out, paths, stamp)

        dl_new = 0
        dl_skip = 0
        new_msgs = 0
        dialogs_done = 0
        total_dialogs = 0
        media_reserved = 0
        cursor_updates = 0
        profile_photo_metadata = 0
        profile_photo_downloaded = 0
        profile_photo_errors = 0

        try:
            me = await client.get_me() if sel["include_profile"] else None
            me_id = getattr(me, "id", None) if me else None
            if me:
                raw_recorder.record("account_profile", me, account=name)
                out["me"] = {
                    "id": me.id,
                    "username": me.username,
                    "phone": me.phone,
                    **_tg_name_parts(me),
                }

            _progress_update(job_id, "contacts", 0, 1, "读取联系人")
            contact_ids: set[int] = set()
            if sel["include_contacts"]:
                try:
                    cs = await client(GetContactsRequest(hash=0))
                    raw_recorder.record("contacts_response", cs, account=name)
                    contact_rows = {int(c.user_id): c for c in getattr(cs, "contacts", []) or [] if getattr(c, "user_id", None) is not None}
                    out["contact_summary"]["telegram_contacts"] = len(getattr(cs, "users", []) or [])
                    out["contact_summary"]["saved_count"] = int(getattr(cs, "saved_count", 0) or 0)
                    for u in cs.users:
                        contact_ids.add(int(u.id))
                        meta = contact_rows.get(int(u.id))
                        out["contacts"].append(_tg_user_row(u, mutual=getattr(meta, "mutual", None)))
                except Exception as exc:
                    out["errors"].append({"stage": "contacts", "error": str(exc)})
                try:
                    saved = await client(GetSavedRequest())
                    raw_recorder.record("saved_contacts_response", saved, account=name)
                    out["saved_contacts"] = [_tg_saved_contact_row(c) for c in (saved or [])]
                    out["contact_summary"]["saved_contacts"] = len(out["saved_contacts"])
                except Exception as exc:
                    out["errors"].append({"stage": "saved_contacts", "error": str(exc)})
                try:
                    top = await client(GetTopPeersRequest(
                        offset=0, limit=100, hash=0,
                        correspondents=True, bots_pm=True, bots_inline=False, phone_calls=True,
                        forward_users=True, forward_chats=True, groups=True, channels=True,
                        bots_app=True, bots_guestchat=True,
                    ))
                    raw_recorder.record("top_peers_response", top, account=name)
                    users = {int(getattr(u, "id")): u for u in getattr(top, "users", []) or [] if getattr(u, "id", None) is not None}
                    chats = {int(getattr(c, "id")): c for c in getattr(top, "chats", []) or [] if getattr(c, "id", None) is not None}
                    frequent = []
                    for cat in getattr(top, "categories", []) or []:
                        category = type(getattr(cat, "category", None)).__name__.replace("TopPeerCategory", "") or "Unknown"
                        for peer in getattr(cat, "peers", []) or []:
                            p = getattr(peer, "peer", None)
                            pid = getattr(p, "user_id", None)
                            kind = "user"
                            entity = users.get(int(pid)) if pid is not None else None
                            if entity is None:
                                pid = getattr(p, "chat_id", None)
                                kind = "chat"
                                entity = chats.get(int(pid)) if pid is not None else None
                            if entity is None:
                                pid = getattr(p, "channel_id", None)
                                kind = "channel"
                                entity = chats.get(int(pid)) if pid is not None else None
                            frequent.append({
                                "id": pid,
                                "kind": kind,
                                "category": category,
                                "rating": float(getattr(peer, "rating", 0.0) or 0.0),
                                "username": getattr(entity, "username", None) if entity else None,
                                "title": getattr(entity, "title", None) if entity else None,
                                **(_tg_name_parts(entity) if entity else {"first_name": "", "last_name": "", "name": ""}),
                            })
                    out["frequent_contacts"] = frequent
                except Exception as exc:
                    out["errors"].append({"stage": "frequent_contacts", "error": str(exc)})
            if sel["include_profile"]:
                try:
                    auths = await client(GetAuthorizationsRequest())
                    raw_recorder.record("authorizations_response", auths, account=name)
                    out["sessions"] = [{
                        "hash": str(getattr(a, "hash", "")),
                        "device_model": getattr(a, "device_model", ""),
                        "platform": getattr(a, "platform", ""),
                        "system_version": getattr(a, "system_version", ""),
                        "api_id": getattr(a, "api_id", None),
                        "app_name": getattr(a, "app_name", ""),
                        "app_version": getattr(a, "app_version", ""),
                        "date_created": _tg_dt(getattr(a, "date_created", None)),
                        "date_active": _tg_dt(getattr(a, "date_active", None)),
                        "ip": getattr(a, "ip", ""),
                        "country": getattr(a, "country", ""),
                        "region": getattr(a, "region", ""),
                        "current": bool(getattr(a, "current", False)),
                        "official_app": bool(getattr(a, "official_app", False)),
                    } for a in (getattr(auths, "authorizations", []) or [])]
                except Exception as exc:
                    out["errors"].append({"stage": "sessions", "error": str(exc)})

            if sel.get("include_drafts"):
                draft_state = out["drafts"]
                try:
                    response = await client(GetAllDraftsRequest())
                    response_ref = raw_recorder.record("all_drafts_response", response, account=name, rpc="messages.GetAllDrafts")
                    users = {
                        int(getattr(user, "id")): _tg_user_row(user, source="draft_related_user")
                        for user in (getattr(response, "users", None) or [])
                        if getattr(user, "id", None) is not None
                    }
                    chats = {
                        str(telethon_utils.get_peer_id(chat)): _entity_summary(chat)
                        for chat in (getattr(response, "chats", None) or [])
                    }
                    items = []
                    for update in getattr(response, "updates", None) or []:
                        if type(update).__name__ != "UpdateDraftMessage":
                            continue
                        peer = getattr(update, "peer", None)
                        try:
                            peer_id = telethon_utils.get_peer_id(peer)
                        except Exception:
                            peer_id = None
                        raw_ref = raw_recorder.record(
                            "draft_update", update, account=name, peer_id=peer_id,
                            rpc="messages.GetAllDrafts",
                        )
                        items.append({
                            "peer_id": peer_id,
                            "peer": _tl_normalized(peer),
                            "draft_type": type(getattr(update, "draft", None)).__name__,
                            "draft": _tl_normalized(getattr(update, "draft", None)),
                            "raw_ref": raw_ref,
                        })
                    draft_state.update({
                        "status": "collected",
                        "items": items,
                        "count": len(items),
                        "related_users": users,
                        "related_chats": chats,
                        "raw_ref": response_ref,
                    })
                except Exception as exc:
                    _collection_failure(draft_state, exc, stage="drafts")
                    out["errors"].append({"stage": "drafts", "error_type": type(exc).__name__, "error": str(exc)[:300]})

            if sel.get("include_dialog_folders"):
                folder_state = out["dialog_folders"]
                folder_items: list[dict[str, Any]] = []
                try:
                    response = await client(GetDialogFiltersRequest())
                    response_ref = raw_recorder.record("dialog_filters_response", response, account=name, rpc="messages.GetDialogFilters")
                    for position, dialog_filter in enumerate(getattr(response, "filters", None) or []):
                        raw_ref = raw_recorder.record(
                            "dialog_filter", dialog_filter, account=name, position=position,
                            rpc="messages.GetDialogFilters",
                        )
                        folder_items.append({
                            "kind": "filter",
                            "position": position,
                            "filter_type": type(dialog_filter).__name__,
                            "filter_id": getattr(dialog_filter, "id", None),
                            "filter": _tl_normalized(dialog_filter),
                            "raw_ref": raw_ref,
                        })
                    folder_state["raw_ref"] = response_ref
                    folder_state.update({
                        "status": "partial" if folder_state.get("errors") else "collected",
                        "items": folder_items,
                        "count": len(folder_items),
                    })
                except Exception as exc:
                    _collection_failure(folder_state, exc, stage="dialog_folders")
                    out["errors"].append({"stage": "dialog_folders", "error_type": type(exc).__name__, "error": str(exc)[:300]})

            dialogs = []
            if sel["include_dialogs"] or sel["include_messages"]:
                async for d in client.iter_dialogs(limit=dialog_limit):
                    check_cancel()
                    if dialog_ids and int(d.id) not in dialog_ids:
                        continue
                    type_info = _dialog_type_info(d, me_id=me_id, contact_ids=contact_ids)
                    if not dialog_type_filter:
                        continue
                    if not any(t in dialog_type_filter for t in type_info.get("tags", [])):
                        continue
                    raw_recorder.record(
                        "dialog_entity",
                        getattr(d, "entity", None),
                        dialog_id=int(d.id),
                        dialog_name=d.name or str(d.id),
                    )
                    if sel.get("include_dialog_folders"):
                        dialog_obj = getattr(d, "dialog", None)
                        folder_relation = {
                            "kind": "dialog_folder_relation",
                            "dialog_id": int(d.id),
                            "dialog_name": d.name or str(d.id),
                            "folder_id": getattr(dialog_obj, "folder_id", None),
                            "archived": int(getattr(dialog_obj, "folder_id", 0) or 0) == 1,
                            "pinned": bool(getattr(dialog_obj, "pinned", False)),
                            "unread_mark": bool(getattr(dialog_obj, "unread_mark", False)),
                            "view_forum_as_messages": bool(getattr(dialog_obj, "view_forum_as_messages", False)),
                        }
                        folder_relation["raw_ref"] = raw_recorder.record(
                            "dialog_folder_relation", folder_relation,
                            dialog_id=int(d.id), dialog_name=d.name or str(d.id),
                            source="telethon_dialog_projection_without_draft",
                        )
                        out["dialog_folders"].setdefault("items", []).append(folder_relation)
                        out["dialog_folders"]["count"] = len(out["dialog_folders"]["items"])
                        if out["dialog_folders"].get("status") in {"error", "permission_denied"}:
                            out["dialog_folders"]["status"] = "partial"
                    dialogs.append((d, type_info))

            total_dialogs = len(dialogs)
            _progress_update(job_id, "dialogs", 0, total_dialogs or 1, "枚举会话")

            stats_lock = asyncio.Lock()
            dialog_sem = asyncio.Semaphore(dialog_workers)
            media_sem = asyncio.Semaphore(media_workers)
            profile_photo_cache: dict[tuple[str, int], list[dict[str, Any]]] = {}
            full_entity_source_cache: dict[tuple[str, int], Any] = {}

            async def record_throttle(stage: str, seconds: int | None, detail: str) -> None:
                item = {
                    "stage": stage,
                    "seconds": int(seconds or 0),
                    "detail": detail[:200],
                    "time": _now(),
                }
                async with stats_lock:
                    out["throttle"]["events"] += 1
                    out["throttle"]["last"] = item
                    out["throttle"]["items"].append(item)
                    out["throttle"]["items"] = out["throttle"]["items"][-50:]
                _update_job(job_id, throttle=out["throttle"])

            async def collect_profile_photos(entity: Any, *, context_id: Any, context_name: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
                """Fix the selected peer's avatar history and hash every downloaded file."""
                nonlocal profile_photo_metadata, profile_photo_downloaded, profile_photo_errors
                if not sel.get("include_profile_photos") or entity is None:
                    return [], []
                kind = _dialog_entity_kind(entity)
                entity_id = getattr(entity, "id", None)
                if entity_id is None or kind == "unknown":
                    return [], [{"stage": "profile_photos", "error": "无法确定实体类型或 ID"}]
                cache_key = (kind, int(entity_id))
                if cache_key in profile_photo_cache:
                    return profile_photo_cache[cache_key], []

                rows: list[dict[str, Any]] = []
                errors: list[dict[str, Any]] = []
                seen_photo_ids: set[str] = set()
                photo_root = _ensure_dir(os.path.join(media_dir, "profile_photos"))
                for list_attempt in (1, 2):
                    try:
                        position = len(rows)
                        async for photo in client.iter_profile_photos(entity, limit=profile_photo_limit):
                            check_cancel()
                            photo_id = getattr(photo, "id", None)
                            photo_key = str(photo_id if photo_id is not None else position)
                            if photo_key in seen_photo_ids:
                                continue
                            seen_photo_ids.add(photo_key)
                            raw_ref = raw_recorder.record(
                                "profile_photo",
                                photo,
                                entity_type=kind,
                                entity_id=int(entity_id),
                                context_id=context_id,
                                context_name=context_name,
                                position=position,
                            )
                            row = _profile_photo_to_evidence(
                                photo,
                                entity_type=kind,
                                entity_id=int(entity_id),
                                position=position,
                                raw_ref=raw_ref,
                            )
                            async with stats_lock:
                                profile_photo_metadata += 1
                            if 'photo' not in media_budget.policy['media_types']:
                                row['media_skipped'] = 'excluded_by_storage_policy'
                                rows.append(row); position += 1
                                continue
                            safe_entity = _safe_component(str(entity_id))
                            safe_photo = _safe_component(photo_key)
                            target = os.path.join(photo_root, f"{kind}_{safe_entity}_{safe_photo}")
                            downloaded = False
                            for download_attempt in (1, 2):
                                try:
                                    async with media_sem:
                                        check_cancel()
                                        fp = await asyncio.wait_for(
                                            media_budget.download(client, photo, target, kind='photo'),
                                            timeout=media_download_timeout_seconds,
                                        )
                                    if fp and os.path.isfile(fp):
                                        row.update({
                                            "media_file": _archive_relative(fp),
                                            "media_sha256": _sha256_file(fp),
                                            "media_size": os.path.getsize(fp),
                                        })
                                        async with stats_lock:
                                            profile_photo_downloaded += 1
                                        downloaded = True
                                    else:
                                        row["media_error"] = "Telegram 未返回头像文件路径"
                                    break
                                except Exception as exc:
                                    fw = _flood_wait_seconds(exc)
                                    if fw is not None and download_attempt == 1 and max_flood_wait_seconds > 0 and fw <= max_flood_wait_seconds:
                                        await record_throttle("profile_photo_download", fw, str(exc))
                                        await asyncio.sleep(fw)
                                        continue
                                    row["media_error"] = str(exc)[:200]
                                    if fw is not None:
                                        await record_throttle("profile_photo_download_blocked", fw, str(exc))
                                    break
                            if not downloaded:
                                error_row = {
                                    "stage": "profile_photo_download",
                                    "entity_type": kind,
                                    "entity_id": int(entity_id),
                                    "photo_id": photo_id,
                                    "error": str(row.get("media_error") or "头像文件未下载")[:200],
                                }
                                errors.append(error_row)
                                async with stats_lock:
                                    profile_photo_errors += 1
                                    out["errors"].append(error_row)
                            rows.append(row)
                            position += 1
                        break
                    except Exception as exc:
                        fw = _flood_wait_seconds(exc)
                        if fw is not None and list_attempt == 1 and max_flood_wait_seconds > 0 and fw <= max_flood_wait_seconds:
                            await record_throttle("profile_photo_list", fw, str(exc))
                            await asyncio.sleep(fw)
                            continue
                        error_row = {
                            "stage": "profile_photo_list",
                            "entity_type": kind,
                            "entity_id": int(entity_id),
                            "error": str(exc)[:200],
                            "flood_wait_seconds": fw,
                        }
                        errors.append(error_row)
                        async with stats_lock:
                            profile_photo_errors += 1
                            out["errors"].append(error_row)
                        break
                profile_photo_cache[cache_key] = rows
                return rows, errors

            async def collect_entity_detail(entity: Any, *, context_id: Any, context_name: str) -> dict[str, Any]:
                """Collect one peer's matching Full* response plus its optional avatar history."""
                kind = _dialog_entity_kind(entity)
                detail: dict[str, Any] = {
                    "status": "profile_photos_only" if sel.get("include_profile_photos") else "not_requested",
                    "rpc": "",
                    "entity_type": kind,
                    "entity": _entity_summary(entity),
                    "summary": {},
                    "full": {},
                    "related_user_ids": [],
                    "related_chat_ids": [],
                    "profile_photos": [],
                    "errors": [],
                }
                if sel.get("include_entity_details") or sel.get("include_group_calls"):
                    if kind == "user":
                        rpc = "users.GetFullUser"
                        request_obj = GetFullUserRequest(id=entity)
                        raw_kind = "full_user_response"
                    elif kind == "channel":
                        rpc = "channels.GetFullChannel"
                        request_obj = GetFullChannelRequest(channel=entity)
                        raw_kind = "full_channel_response"
                    elif kind == "chat":
                        rpc = "messages.GetFullChat"
                        request_obj = GetFullChatRequest(chat_id=int(getattr(entity, "id")))
                        raw_kind = "full_chat_response"
                    else:
                        rpc = ""
                        request_obj = None
                        raw_kind = "full_entity_response"
                    detail["rpc"] = rpc
                    if request_obj is None:
                        detail["status"] = "unsupported"
                        detail["errors"].append({"stage": "entity_detail", "error": "不支持的 Telegram 实体类型"})
                    else:
                        for attempt in (1, 2):
                            try:
                                check_cancel()
                                response = await client(request_obj)
                                if getattr(entity, "id", None) is not None:
                                    full_entity_source_cache[(kind, int(getattr(entity, "id")))] = response
                                raw_ref = raw_recorder.record(
                                    raw_kind,
                                    response,
                                    entity_type=kind,
                                    entity_id=getattr(entity, "id", None),
                                    context_id=context_id,
                                    context_name=context_name,
                                    rpc=rpc,
                                )
                                detail = _full_entity_to_evidence(response, entity, rpc=rpc, raw_ref=raw_ref)
                                break
                            except Exception as exc:
                                fw = _flood_wait_seconds(exc)
                                if fw is not None and attempt == 1 and max_flood_wait_seconds > 0 and fw <= max_flood_wait_seconds:
                                    await record_throttle("entity_detail", fw, str(exc))
                                    await asyncio.sleep(fw)
                                    continue
                                error_row = {
                                    "stage": "entity_detail",
                                    "entity_type": kind,
                                    "entity_id": getattr(entity, "id", None),
                                    "context_id": context_id,
                                    "rpc": rpc,
                                    "flood_wait_seconds": fw,
                                    "error": str(exc)[:200],
                                }
                                detail["status"] = "error"
                                detail["errors"].append(error_row)
                                async with stats_lock:
                                    out["errors"].append(error_row)
                                break
                photos, photo_errors = await collect_profile_photos(
                    entity,
                    context_id=context_id,
                    context_name=context_name,
                )
                detail["profile_photos"] = photos
                detail["errors"].extend(photo_errors)
                return detail

            if me and (sel.get("include_entity_details") or sel.get("include_profile_photos")):
                _progress_update(job_id, "profile", 0, 1, "固定当前账号完整资料与头像历史")
                out["me_full"] = await collect_entity_detail(
                    me,
                    context_id=getattr(me, "id", None),
                    context_name=out["me"].get("name") or name,
                )

            async def download_selected_media(message: Any, dialog_id: Any, message_id: Any) -> dict[str, Any]:
                """Download one media object through the shared Telethon client with bounded concurrency."""
                nonlocal dl_new
                key = f"{dialog_id}_{message_id}"
                target = os.path.join(media_dir, key)
                previous=prior_media.get((int(dialog_id),int(message_id)))
                if previous:
                    from .tg_quality import media_identity
                    from .account_isolation import owned_file
                    current=_message_to_evidence(message)
                    if media_identity(previous)==media_identity(current) and len(media_identity(current))==3 and media_identity(current)[-1] is not None:
                        source=owned_file(entry,_resolve_archive_reference(previous['media_file']))
                        if source.is_file() and _sha256_file(str(source))==previous.get('media_sha256'):
                            size=source.stat().st_size
                            media_budget.check(_media_kind(message),size,size)
                            media_budget.used+=size
                            dest=target+source.suffix
                            try: os.link(source,dest)
                            except OSError: shutil.copy2(source,dest)
                            async with stats_lock: dl_new+=1
                            return {'media_file':_archive_relative(dest),'media_sha256':previous['media_sha256'],
                                    'media_size':os.path.getsize(dest),'media_reused_from':previous['media_file']}
                for attempt in (1, 2):
                    try:
                        async with media_sem:
                            check_cancel()
                            fp = await asyncio.wait_for(
                                media_budget.download(client, message, target),
                                timeout=media_download_timeout_seconds,
                            )
                        if fp and os.path.isfile(fp):
                            rec = {
                                "media_file": _archive_relative(fp),
                                "media_sha256": _sha256_file(fp),
                                "media_size": os.path.getsize(fp),
                                "media_transfer": media_budget.receipts.get(fp, {'resumed_bytes': 0, 'verification': 'local_sha256', 'server_hash_verified': False}),
                            }
                            async with stats_lock:
                                dl_new += 1
                            return rec
                        async with stats_lock:
                            out["media"]["errors"] += 1
                        return {"media_error": "Telegram 未返回可保存的附件文件"}
                    except Exception as exc:
                        fw = _flood_wait_seconds(exc)
                        if fw is not None and attempt == 1 and max_flood_wait_seconds > 0 and fw <= max_flood_wait_seconds:
                            await record_throttle("media_download", fw, str(exc))
                            await asyncio.sleep(fw)
                            continue
                        async with stats_lock:
                            out["media"]["errors"] += 1
                        if fw is not None:
                            await record_throttle("media_download_blocked", fw, str(exc))
                        return {"media_error": str(exc)[:160], 'media_error_type':type(exc).__name__,
                                'flood_wait_seconds':fw, 'storage_error':getattr(exc,'errno',None)==28}

            async def reserve_media_slot() -> bool:
                nonlocal media_reserved, dl_skip
                async with stats_lock:
                    if media_cap == 0 or media_reserved < media_cap:
                        media_reserved += 1
                        return True
                    dl_skip += 1
                    return False

            async def process_dialog(d: Any, type_info: dict[str, Any]) -> dict[str, Any]:
                nonlocal new_msgs, dl_skip
                async with dialog_sem:
                    check_cancel()
                    messages: list[dict[str, Any]] = []
                    pending_media: set[asyncio.Task] = set()
                    explicit_min_id = int(sel.get("min_id") or 0)
                    effective_min_id = int(sel["sync_min_ids"][str(d.id)]) if str(d.id) in sel["sync_min_ids"] else (_cursor_min_id(cursors, d.id, explicit_min_id) if resume_from_cursor else explicit_min_id)
                    max_message_id = 0
                    dialog_msg_count = 0
                    dialog_media_seen = 0
                    last_progress_emit = 0.0

                    def dialog_label() -> str:
                        return d.name or str(d.id)

                    def emit_dialog_progress(force: bool = False) -> None:
                        nonlocal last_progress_emit
                        now = time.monotonic()
                        if not force and now - last_progress_emit < 2.0:
                            return
                        last_progress_emit = now
                        percent = round(min(1.0, dialogs_done / max(total_dialogs, 1)) * 100, 1)
                        _update_job(job_id, phase="messages", progress={
                            "done": dialogs_done,
                            "total": total_dialogs or 1,
                            "percent": percent,
                            "label": f"处理中: {dialog_label()} · {dialog_msg_count} 条消息 · {dialog_media_seen} 个媒体",
                            "dialogs_done": dialogs_done,
                            "current_dialog": {
                                "id": int(d.id),
                                "name": dialog_label(),
                                "messages": dialog_msg_count,
                                "media_seen": dialog_media_seen,
                            },
                            "messages": new_msgs,
                            "media": dl_new,
                            "dialog_workers": dialog_workers,
                            "media_workers": media_workers,
                        })

                    async def flush_pending_media(force_all: bool = False) -> None:
                        nonlocal pending_media
                        if not pending_media:
                            return
                        if force_all:
                            await asyncio.gather(*pending_media, return_exceptions=True)
                            pending_media = set()
                            return
                        done, pending = await asyncio.wait(pending_media, return_when=asyncio.FIRST_COMPLETED)
                        for item in done:
                            try:
                                await item
                            except Exception:
                                pass
                        pending_media = set(pending)

                    async def attach_media(rec: dict[str, Any], message: Any, dialog_id: Any, message_id: Any) -> None:
                        try:
                            rec.update(await download_selected_media(message, dialog_id, message_id))
                        except Exception as exc:
                            rec.update(media_error=str(exc)[:160],media_error_type=type(exc).__name__)
                            async with stats_lock: out['media']['errors'] += 1

                    async def collect_referenced_messages(message_rows: list[dict[str, Any]]) -> dict[str, Any]:
                        state = _collection_state(
                            requested=bool(sel.get("include_referenced_messages")),
                            rpc="messages.GetMessages / channels.GetMessages",
                            applicable=bool(sel.get("include_messages")),
                        )
                        if state["status"] != "pending":
                            return state
                        local_ids = {int(row.get("id") or 0) for row in message_rows if row.get("id") is not None}
                        reference_ids = []
                        for row in message_rows:
                            ref_id = row.get("reply_to_msg_id")
                            if ref_id is None:
                                continue
                            ref_id = int(ref_id)
                            if ref_id not in reference_ids:
                                reference_ids.append(ref_id)
                        if reference_limit > 0:
                            reference_ids = reference_ids[:reference_limit]
                        missing_ids = [ref_id for ref_id in reference_ids if ref_id not in local_ids]
                        fetched: dict[int, dict[str, Any]] = {}
                        try:
                            for start in range(0, len(missing_ids), 100):
                                check_cancel()
                                chunk = missing_ids[start:start + 100]
                                result = await client.get_messages(d.id, ids=chunk)
                                values = list(result) if isinstance(result, (list, tuple)) or hasattr(result, "__iter__") else [result]
                                for message in values:
                                    if message is None or type(message).__name__ == "MessageEmpty":
                                        continue
                                    mid = int(getattr(message, "id", 0) or 0)
                                    raw_ref = raw_recorder.record(
                                        "referenced_message", message,
                                        dialog_id=int(d.id), dialog_name=dialog_label(), message_id=mid,
                                    )
                                    fetched[mid] = _message_to_evidence(message, raw_ref=raw_ref)
                            unresolved = sorted(set(missing_ids) - set(fetched))
                            for row in message_rows:
                                ref_id = row.get("reply_to_msg_id")
                                if ref_id is None:
                                    continue
                                ref_id = int(ref_id)
                                row["reply_resolution"] = {
                                    "message_id": ref_id,
                                    "status": "in_selected_messages" if ref_id in local_ids else "fetched" if ref_id in fetched else "unavailable",
                                }
                            state.update({
                                "status": "partial" if unresolved else "collected",
                                "items": [fetched[mid] for mid in sorted(fetched)],
                                "count": len(fetched),
                                "reference_ids": reference_ids,
                                "local_reference_ids": sorted(set(reference_ids) & local_ids),
                                "missing_ids": unresolved,
                            })
                        except Exception as exc:
                            _collection_failure(state, exc, stage="referenced_messages")
                            if fetched:
                                state.update(status="partial", items=list(fetched.values()), count=len(fetched))
                        return state

                    async def collect_forum_topics(message_rows: list[dict[str, Any]]) -> dict[str, Any]:
                        applicable = "group_forum" in (type_info.get("tags") or [])
                        state = _collection_state(
                            requested=bool(sel.get("include_forum_topics")),
                            rpc="messages.GetForumTopics + messages.GetReplies",
                            applicable=applicable,
                        )
                        if state["status"] != "pending":
                            return state
                        acquired = {int(row.get("id") or 0): row for row in message_rows if row.get("id") is not None}
                        topics: list[dict[str, Any]] = []
                        seen_topic_ids: set[int] = set()
                        offset_date = None
                        offset_id = 0
                        offset_topic = 0
                        reported_count = 0
                        try:
                            while forum_topic_limit == 0 or len(topics) < forum_topic_limit:
                                check_cancel()
                                page_limit = min(100, forum_topic_limit - len(topics)) if forum_topic_limit else 100
                                response = await client(GetForumTopicsRequest(
                                    peer=d.id,
                                    offset_date=offset_date,
                                    offset_id=offset_id,
                                    offset_topic=offset_topic,
                                    limit=max(1, page_limit),
                                    q=None,
                                ))
                                response_ref = raw_recorder.record(
                                    "forum_topics_response", response,
                                    dialog_id=int(d.id), dialog_name=dialog_label(),
                                    rpc="messages.GetForumTopics",
                                )
                                reported_count = max(reported_count, int(getattr(response, "count", 0) or 0))
                                response_messages = {
                                    int(getattr(message, "id", 0) or 0): message
                                    for message in (getattr(response, "messages", None) or [])
                                }
                                page_topics = list(getattr(response, "topics", None) or [])
                                added = 0
                                for topic in page_topics:
                                    topic_id = int(getattr(topic, "id", 0) or 0)
                                    if not topic_id or topic_id in seen_topic_ids:
                                        continue
                                    seen_topic_ids.add(topic_id)
                                    topic_ref = raw_recorder.record(
                                        "forum_topic", topic,
                                        dialog_id=int(d.id), dialog_name=dialog_label(), topic_id=topic_id,
                                    )
                                    root_message = response_messages.get(topic_id) or response_messages.get(int(getattr(topic, "top_message", 0) or 0))
                                    root_row = acquired.get(topic_id)
                                    if root_row is None and root_message is not None:
                                        root_ref = raw_recorder.record(
                                            "forum_topic_message", root_message,
                                            dialog_id=int(d.id), topic_id=topic_id,
                                            message_id=getattr(root_message, "id", None),
                                        )
                                        root_row = _message_to_evidence(root_message, raw_ref=root_ref)
                                    floors: list[dict[str, Any]] = []
                                    async for reply in client.iter_messages(d.id, reply_to=topic_id, limit=forum_reply_limit):
                                        check_cancel()
                                        reply_id = int(getattr(reply, "id", 0) or 0)
                                        if reply_id == topic_id:
                                            continue
                                        md = _message_datetime(getattr(reply, "date", None))
                                        if md and ((date_from and md < date_from) or (date_to and md > date_to)):
                                            continue
                                        if reply_id in acquired:
                                            floors.append(acquired[reply_id])
                                        else:
                                            reply_ref = raw_recorder.record(
                                                "forum_reply_message", reply,
                                                dialog_id=int(d.id), dialog_name=dialog_label(),
                                                topic_id=topic_id, message_id=reply_id,
                                            )
                                            reply_row = _message_to_evidence(reply, raw_ref=reply_ref)
                                            reply_row["supplementary_media_download"] = "not_requested"
                                            floors.append(reply_row)
                                    topics.append({
                                        "topic_id": topic_id,
                                        "title": getattr(topic, "title", "") or "",
                                        "icon_color": getattr(topic, "icon_color", None),
                                        "icon_emoji_id": getattr(topic, "icon_emoji_id", None),
                                        "top_message": getattr(topic, "top_message", None),
                                        "date": _tg_dt(getattr(topic, "date", None)),
                                        "closed": bool(getattr(topic, "closed", False)),
                                        "pinned": bool(getattr(topic, "pinned", False)),
                                        "hidden": bool(getattr(topic, "hidden", False)),
                                        "unread_count": int(getattr(topic, "unread_count", 0) or 0),
                                        "topic": _tl_normalized(topic),
                                        "root_message": root_row,
                                        "replies": sorted(floors, key=lambda row: (str(row.get("date") or ""), int(row.get("id") or 0))),
                                        "reply_count_observed": len(floors),
                                        "raw_ref": topic_ref,
                                        "page_raw_ref": response_ref,
                                    })
                                    added += 1
                                    if forum_topic_limit and len(topics) >= forum_topic_limit:
                                        break
                                if not page_topics or added == 0 or len(page_topics) < page_limit:
                                    break
                                last = page_topics[-1]
                                next_offsets = (
                                    getattr(last, "date", None),
                                    int(getattr(last, "top_message", 0) or 0),
                                    int(getattr(last, "id", 0) or 0),
                                )
                                if next_offsets == (offset_date, offset_id, offset_topic):
                                    state.setdefault("errors", []).append({"stage": "forum_topics", "error": "分页游标未推进，已停止以避免重复采集"})
                                    break
                                offset_date, offset_id, offset_topic = next_offsets
                            state.update({
                                "status": "partial" if state.get("errors") else "collected",
                                "items": topics,
                                "count": len(topics),
                                "reported_count": reported_count,
                                "reply_count": sum(int(topic.get("reply_count_observed") or 0) for topic in topics),
                            })
                        except Exception as exc:
                            _collection_failure(state, exc, stage="forum_topics")
                            if topics:
                                state.update(
                                    status="partial", items=topics, count=len(topics), reported_count=reported_count,
                                    reply_count=sum(int(topic.get("reply_count_observed") or 0) for topic in topics),
                                )
                        return state

                    async def collect_scheduled_messages() -> dict[str, Any]:
                        state = _collection_state(
                            requested=bool(sel.get("include_scheduled_messages")),
                            rpc="messages.GetScheduledHistory",
                        )
                        if state["status"] != "pending":
                            return state
                        try:
                            response = await client(GetScheduledHistoryRequest(peer=d.id, hash=0))
                            response_ref = raw_recorder.record(
                                "scheduled_history_response", response,
                                dialog_id=int(d.id), dialog_name=dialog_label(),
                                rpc="messages.GetScheduledHistory",
                            )
                            items = []
                            for message in getattr(response, "messages", None) or []:
                                raw_ref = raw_recorder.record(
                                    "scheduled_message", message,
                                    dialog_id=int(d.id), dialog_name=dialog_label(),
                                    message_id=getattr(message, "id", None),
                                )
                                item = _message_to_evidence(message, raw_ref=raw_ref)
                                item["supplementary_media_download"] = "not_requested"
                                items.append(item)
                            state.update(status="collected", items=items, count=len(items), raw_ref=response_ref)
                        except Exception as exc:
                            _collection_failure(state, exc, stage="scheduled_messages")
                        return state

                    async def collect_admin_log() -> dict[str, Any]:
                        applicable = any(t in (type_info.get("tags") or []) for t in (
                            "group_super", "group_forum", "channel_public", "channel_private", "linked_discussion",
                        ))
                        state = _collection_state(
                            requested=bool(sel.get("include_admin_log")),
                            rpc="channels.GetAdminLog",
                            applicable=applicable,
                        )
                        if state["status"] != "pending":
                            return state
                        events: list[dict[str, Any]] = []
                        seen_ids: set[int] = set()
                        max_id = 0
                        try:
                            while admin_log_limit == 0 or len(events) < admin_log_limit:
                                check_cancel()
                                page_limit = min(100, admin_log_limit - len(events)) if admin_log_limit else 100
                                response = await client(GetAdminLogRequest(
                                    channel=d.id, q="", max_id=max_id, min_id=0,
                                    limit=max(1, page_limit), events_filter=None, admins=None,
                                ))
                                page_ref = raw_recorder.record(
                                    "admin_log_response", response,
                                    dialog_id=int(d.id), dialog_name=dialog_label(),
                                    rpc="channels.GetAdminLog", max_id=max_id,
                                )
                                page_events = list(getattr(response, "events", None) or [])
                                added = 0
                                for event in page_events:
                                    event_id = int(getattr(event, "id", 0) or 0)
                                    if not event_id or event_id in seen_ids:
                                        continue
                                    seen_ids.add(event_id)
                                    raw_ref = raw_recorder.record(
                                        "admin_log_event", event,
                                        dialog_id=int(d.id), dialog_name=dialog_label(), event_id=event_id,
                                    )
                                    action = getattr(event, "action", None)
                                    events.append({
                                        "event_id": event_id,
                                        "date": _tg_dt(getattr(event, "date", None)),
                                        "user_id": getattr(event, "user_id", None),
                                        "action_type": type(action).__name__,
                                        "action": _tl_normalized(action),
                                        "event": _tl_normalized(event),
                                        "raw_ref": raw_ref,
                                        "page_raw_ref": page_ref,
                                    })
                                    added += 1
                                if not page_events or added == 0 or len(page_events) < page_limit:
                                    break
                                next_max_id = min((int(getattr(event, "id", 0) or 0) for event in page_events), default=0)
                                if not next_max_id or next_max_id == max_id:
                                    state.setdefault("errors", []).append({"stage": "admin_log", "error": "分页游标未推进，已停止以避免重复采集"})
                                    break
                                max_id = next_max_id
                            state.update({
                                "status": "partial" if state.get("errors") else "collected",
                                "items": events,
                                "count": len(events),
                            })
                        except Exception as exc:
                            _collection_failure(state, exc, stage="admin_log")
                            if events:
                                state.update(status="partial", items=events, count=len(events))
                        return state

                    async def collect_invite_importers(*, requested: bool, link: str | None, limit_value: int, stage: str) -> dict[str, Any]:
                        state = _collection_state(
                            requested=True,
                            rpc="messages.GetChatInviteImporters",
                        )
                        importers: list[dict[str, Any]] = []
                        seen: set[tuple[int, str]] = set()
                        offset_date = None
                        offset_user: Any = InputUserEmpty()
                        reported_count = 0
                        try:
                            while limit_value == 0 or len(importers) < limit_value:
                                check_cancel()
                                page_limit = min(100, limit_value - len(importers)) if limit_value else 100
                                response = await client(GetChatInviteImportersRequest(
                                    peer=d.id,
                                    offset_date=offset_date,
                                    offset_user=offset_user,
                                    limit=max(1, page_limit),
                                    requested=True if requested else None,
                                    link=link,
                                    q=None,
                                ))
                                page_ref = raw_recorder.record(
                                    "chat_invite_importers_response", response,
                                    dialog_id=int(d.id), dialog_name=dialog_label(),
                                    requested=requested, link=link or "", stage=stage,
                                    rpc="messages.GetChatInviteImporters",
                                )
                                reported_count = max(reported_count, int(getattr(response, "count", 0) or 0))
                                users_by_id = {
                                    int(getattr(user, "id")): user
                                    for user in (getattr(response, "users", None) or [])
                                    if getattr(user, "id", None) is not None
                                }
                                page = list(getattr(response, "importers", None) or [])
                                added = 0
                                for importer in page:
                                    user_id = int(getattr(importer, "user_id", 0) or 0)
                                    date = _tg_dt(getattr(importer, "date", None))
                                    key = (user_id, date)
                                    if key in seen:
                                        continue
                                    seen.add(key)
                                    raw_ref = raw_recorder.record(
                                        "chat_invite_importer", importer,
                                        dialog_id=int(d.id), user_id=user_id,
                                        requested=requested, link=link or "", stage=stage,
                                    )
                                    user = users_by_id.get(user_id)
                                    importers.append({
                                        "user_id": user_id,
                                        "date": date,
                                        "requested": bool(getattr(importer, "requested", False)),
                                        "via_chatlist": bool(getattr(importer, "via_chatlist", False)),
                                        "about": getattr(importer, "about", None),
                                        "approved_by": getattr(importer, "approved_by", None),
                                        "importer": _tl_normalized(importer),
                                        "user": _tg_user_row(user, source=stage) if user is not None else {},
                                        "raw_ref": raw_ref,
                                        "page_raw_ref": page_ref,
                                    })
                                    added += 1
                                if not page or added == 0 or len(page) < page_limit:
                                    break
                                last = page[-1]
                                last_user = users_by_id.get(int(getattr(last, "user_id", 0) or 0))
                                next_date = getattr(last, "date", None)
                                if last_user is None or (next_date == offset_date and getattr(last_user, "id", None) == getattr(offset_user, "user_id", None)):
                                    state.setdefault("errors", []).append({"stage": stage, "error": "分页游标缺失或未推进，已停止以避免重复采集"})
                                    break
                                offset_date = next_date
                                offset_user = last_user
                            state.update({
                                "status": "partial" if state.get("errors") else "collected",
                                "items": importers,
                                "count": len(importers),
                                "reported_count": reported_count,
                            })
                        except Exception as exc:
                            _collection_failure(state, exc, stage=stage)
                            if importers:
                                state.update(status="partial", items=importers, count=len(importers), reported_count=reported_count)
                        return state

                    async def collect_join_requests() -> dict[str, Any]:
                        applicable = any(t in (type_info.get("tags") or []) for t in (
                            "group_basic", "group_super", "group_forum", "channel_public", "channel_private", "linked_discussion",
                        ))
                        if not sel.get("include_join_requests"):
                            return _collection_state(requested=False, rpc="messages.GetChatInviteImporters(requested=true)", applicable=applicable)
                        if not applicable:
                            return _collection_state(requested=True, rpc="messages.GetChatInviteImporters(requested=true)", applicable=False)
                        return await collect_invite_importers(
                            requested=True, link=None, limit_value=join_request_limit, stage="join_requests",
                        )

                    async def collect_invite_history() -> dict[str, Any]:
                        applicable = any(t in (type_info.get("tags") or []) for t in (
                            "group_basic", "group_super", "group_forum", "channel_public", "channel_private", "linked_discussion",
                        ))
                        state = _collection_state(
                            requested=bool(sel.get("include_invite_history")),
                            rpc="messages.GetAdminsWithInvites + messages.GetExportedChatInvites + messages.GetChatInviteImporters",
                            applicable=applicable,
                        )
                        if state["status"] != "pending":
                            return state
                        invite_rows: list[dict[str, Any]] = []
                        try:
                            admins_response = await client(GetAdminsWithInvitesRequest(peer=d.id))
                            admins_ref = raw_recorder.record(
                                "admins_with_invites_response", admins_response,
                                dialog_id=int(d.id), dialog_name=dialog_label(),
                                rpc="messages.GetAdminsWithInvites",
                            )
                            users_by_id = {
                                int(getattr(user, "id")): user
                                for user in (getattr(admins_response, "users", None) or [])
                                if getattr(user, "id", None) is not None
                            }
                            admin_rows = list(getattr(admins_response, "admins", None) or [])
                            if not admin_rows and me is not None:
                                admin_rows = [type("CurrentInviteAdmin", (), {"admin_id": getattr(me, "id", None), "invites_count": None, "revoked_invites_count": None})()]
                                users_by_id[int(getattr(me, "id"))] = me
                            for admin in admin_rows:
                                admin_id = int(getattr(admin, "admin_id", 0) or 0)
                                admin_user = users_by_id.get(admin_id)
                                if admin_user is None:
                                    try:
                                        admin_user = await client.get_entity(admin_id)
                                    except Exception:
                                        state.setdefault("errors", []).append({"stage": "invite_admin", "admin_id": admin_id, "error": "无法解析管理员实体"})
                                        continue
                                for revoked in (False, True):
                                    offset_date = None
                                    offset_link = None
                                    while invite_limit == 0 or len(invite_rows) < invite_limit:
                                        check_cancel()
                                        page_limit = min(100, invite_limit - len(invite_rows)) if invite_limit else 100
                                        response = await client(GetExportedChatInvitesRequest(
                                            peer=d.id,
                                            admin_id=admin_user,
                                            limit=max(1, page_limit),
                                            revoked=True if revoked else None,
                                            offset_date=offset_date,
                                            offset_link=offset_link,
                                        ))
                                        page_ref = raw_recorder.record(
                                            "exported_chat_invites_response", response,
                                            dialog_id=int(d.id), dialog_name=dialog_label(), admin_id=admin_id,
                                            revoked=revoked, rpc="messages.GetExportedChatInvites",
                                        )
                                        page = list(getattr(response, "invites", None) or [])
                                        for invite in page:
                                            link = str(getattr(invite, "link", "") or "")
                                            raw_ref = raw_recorder.record(
                                                "exported_chat_invite", invite,
                                                dialog_id=int(d.id), admin_id=admin_id, revoked=revoked, link=link,
                                            )
                                            usage_details = _collection_state(
                                                requested=False,
                                                rpc="messages.GetChatInviteImporters(link=...)",
                                            )
                                            if link and (int(getattr(invite, "usage", 0) or 0) > 0 or int(getattr(invite, "requested", 0) or 0) > 0):
                                                usage_details = await collect_invite_importers(
                                                    requested=False, link=link,
                                                    limit_value=invite_importer_limit,
                                                    stage="invite_usage",
                                                )
                                            invite_rows.append({
                                                "link": link,
                                                "admin_id": admin_id,
                                                "admin": _tg_user_row(admin_user, source="invite_admin"),
                                                "date": _tg_dt(getattr(invite, "date", None)),
                                                "start_date": _tg_dt(getattr(invite, "start_date", None)),
                                                "expire_date": _tg_dt(getattr(invite, "expire_date", None)),
                                                "revoked": bool(getattr(invite, "revoked", False)),
                                                "permanent": bool(getattr(invite, "permanent", False)),
                                                "request_needed": bool(getattr(invite, "request_needed", False)),
                                                "usage": int(getattr(invite, "usage", 0) or 0),
                                                "usage_limit": getattr(invite, "usage_limit", None),
                                                "requested": int(getattr(invite, "requested", 0) or 0),
                                                "title": getattr(invite, "title", None),
                                                "invite": _tl_normalized(invite),
                                                "usage_details": usage_details,
                                                "raw_ref": raw_ref,
                                                "page_raw_ref": page_ref,
                                            })
                                            if invite_limit and len(invite_rows) >= invite_limit:
                                                break
                                        if not page or len(page) < page_limit or (invite_limit and len(invite_rows) >= invite_limit):
                                            break
                                        last = page[-1]
                                        next_offsets = (getattr(last, "date", None), str(getattr(last, "link", "") or ""))
                                        if next_offsets == (offset_date, offset_link):
                                            state.setdefault("errors", []).append({"stage": "invite_history", "admin_id": admin_id, "error": "分页游标未推进"})
                                            break
                                        offset_date, offset_link = next_offsets
                                    if invite_limit and len(invite_rows) >= invite_limit:
                                        break
                                if invite_limit and len(invite_rows) >= invite_limit:
                                    break
                            state.update({
                                "status": "partial" if state.get("errors") else "collected",
                                "items": invite_rows,
                                "count": len(invite_rows),
                                "usage_count": sum(int((row.get("usage_details") or {}).get("count") or 0) for row in invite_rows),
                                "admins": [_tl_normalized(admin) for admin in admin_rows],
                                "raw_ref": admins_ref,
                            })
                        except Exception as exc:
                            _collection_failure(state, exc, stage="invite_history")
                            if invite_rows:
                                state.update(status="partial", items=invite_rows, count=len(invite_rows))
                        return state

                    async def collect_group_call(entity: Any) -> dict[str, Any]:
                        applicable = any(t in (type_info.get("tags") or []) for t in (
                            "group_basic", "group_super", "group_forum", "channel_public", "channel_private", "linked_discussion",
                        ))
                        state = _collection_state(
                            requested=bool(sel.get("include_group_calls")),
                            rpc="phone.GetGroupCall + phone.GetGroupParticipants",
                            applicable=applicable,
                        )
                        if state["status"] != "pending":
                            return state
                        kind = _dialog_entity_kind(entity)
                        source = full_entity_source_cache.get((kind, int(getattr(entity, "id", 0) or 0)))
                        full = getattr(source, "full_user", None) or getattr(source, "full_chat", None)
                        call = getattr(full, "call", None)
                        if call is None:
                            state.update(status="collected", items=[], count=0, call_present=False)
                            if source is None:
                                state.update(status="partial")
                                state["errors"].append({"stage": "group_call", "error": "未取得 FullChat/FullChannel，无法证明当前是否存在群通话"})
                            return state
                        participants: list[dict[str, Any]] = []
                        seen_peers: set[str] = set()
                        try:
                            first_limit = min(100, group_call_participant_limit) if group_call_participant_limit else 100
                            response = await client(GetGroupCallRequest(call=call, limit=max(1, first_limit)))
                            response_ref = raw_recorder.record(
                                "group_call_response", response,
                                dialog_id=int(d.id), dialog_name=dialog_label(), rpc="phone.GetGroupCall",
                            )
                            call_obj = getattr(response, "call", None)
                            call_ref = raw_recorder.record(
                                "group_call", call_obj,
                                dialog_id=int(d.id), dialog_name=dialog_label(),
                            )

                            def append_participants(values: list[Any], page_ref: dict[str, Any]) -> int:
                                added = 0
                                for participant in values:
                                    peer = getattr(participant, "peer", None)
                                    try:
                                        peer_id = telethon_utils.get_peer_id(peer)
                                    except Exception:
                                        peer_id = None
                                    key = str(peer_id if peer_id is not None else getattr(participant, "source", len(participants)))
                                    if key in seen_peers:
                                        continue
                                    seen_peers.add(key)
                                    raw_ref = raw_recorder.record(
                                        "group_call_participant", participant,
                                        dialog_id=int(d.id), peer_id=peer_id,
                                    )
                                    participants.append({
                                        "peer_id": peer_id,
                                        "source": getattr(participant, "source", None),
                                        "date": _tg_dt(getattr(participant, "date", None)),
                                        "active_date": _tg_dt(getattr(participant, "active_date", None)),
                                        "muted": bool(getattr(participant, "muted", False)),
                                        "left": bool(getattr(participant, "left", False)),
                                        "video_joined": bool(getattr(participant, "video_joined", False)),
                                        "participant": _tl_normalized(participant),
                                        "raw_ref": raw_ref,
                                        "page_raw_ref": page_ref,
                                    })
                                    added += 1
                                return added

                            append_participants(list(getattr(response, "participants", None) or []), response_ref)
                            offset = str(getattr(response, "participants_next_offset", "") or "")
                            while offset and (group_call_participant_limit == 0 or len(participants) < group_call_participant_limit):
                                page_limit = min(100, group_call_participant_limit - len(participants)) if group_call_participant_limit else 100
                                page = await client(GetGroupParticipantsRequest(
                                    call=call, ids=[], sources=[], offset=offset, limit=max(1, page_limit),
                                ))
                                page_ref = raw_recorder.record(
                                    "group_call_participants_response", page,
                                    dialog_id=int(d.id), offset=offset, rpc="phone.GetGroupParticipants",
                                )
                                values = list(getattr(page, "participants", None) or [])
                                added = append_participants(values, page_ref)
                                next_offset = str(getattr(page, "next_offset", "") or getattr(page, "participants_next_offset", "") or "")
                                if not values or added == 0 or not next_offset or next_offset == offset:
                                    break
                                offset = next_offset
                            if group_call_participant_limit:
                                participants = participants[:group_call_participant_limit]
                            state.update({
                                "status": "collected",
                                "call_present": True,
                                "call": _tl_normalized(call_obj),
                                "items": participants,
                                "count": len(participants),
                                "reported_participants_count": int(getattr(call_obj, "participants_count", 0) or 0),
                                "raw_ref": call_ref,
                                "response_raw_ref": response_ref,
                            })
                        except Exception as exc:
                            _collection_failure(state, exc, stage="group_call")
                            if participants:
                                state.update(status="partial", items=participants, count=len(participants), call_present=True)
                        return state

                    async def collect_group_members() -> tuple[list[dict[str, Any]], dict[str, Any]]:
                        management_state = _collection_state(
                            requested=bool(sel.get("include_group_member_management")),
                            rpc="channels.GetParticipants (Recent/Admins/Banned/Kicked)",
                            applicable=any(t in (type_info.get("tags") or []) for t in ("group_basic", "group_super", "group_forum")),
                        )
                        if not sel.get("include_group_members"):
                            if management_state["status"] == "pending":
                                management_state.update(status="not_applicable", applicable=False)
                                management_state["errors"].append({"stage": "group_member_management", "error": "必须同时启用群成员列表"})
                            return [], management_state
                        if not any(t in (type_info.get("tags") or []) for t in ("group_basic", "group_super", "group_forum")):
                            return [], management_state
                        member_map: dict[str, dict[str, Any]] = {}

                        async def consume(source_filter: str, participant_filter: Any = None) -> None:
                            iterator = client.iter_participants(d.id, filter=participant_filter)
                            async for user in iterator:
                                check_cancel()
                                participant = getattr(user, "participant", None)
                                raw_recorder.record(
                                    "group_member_user",
                                    user,
                                    dialog_id=int(d.id),
                                    dialog_name=dialog_label(),
                                    source_filter=source_filter,
                                )
                                participant_ref = raw_recorder.record(
                                    "group_member_participant",
                                    participant,
                                    dialog_id=int(d.id),
                                    user_id=getattr(user, "id", None),
                                    source_filter=source_filter,
                                )
                                row = _tg_group_member_row(
                                    user,
                                    dialog_id=int(d.id),
                                    dialog_name=dialog_label(),
                                    participant=participant,
                                )
                                observation = {
                                    "source_filter": source_filter,
                                    "participant_type": type(participant).__name__ if participant is not None else "",
                                    "participant": _tl_normalized(participant),
                                    "raw_ref": participant_ref,
                                }
                                row["management_states"] = [observation]
                                row["management_categories"] = [source_filter]
                                key = str(row.get("id") if row.get("id") is not None else row.get("username") or len(member_map))
                                existing = member_map.get(key)
                                if existing is None:
                                    member_map[key] = row
                                else:
                                    existing.setdefault("management_states", []).append(observation)
                                    if source_filter not in existing.setdefault("management_categories", []):
                                        existing["management_categories"].append(source_filter)
                                    if source_filter == "admins":
                                        existing["admin_rights"] = True
                                        existing["role"] = row.get("role") or existing.get("role")
                                        existing["admin_rights_detail"] = row.get("admin_rights_detail") or existing.get("admin_rights_detail")
                                    if source_filter in {"banned", "kicked"}:
                                        existing["banned_rights"] = row.get("banned_rights") or existing.get("banned_rights")
                                        existing["left"] = row.get("left", existing.get("left"))
                                        existing["kicked_by"] = row.get("kicked_by") or existing.get("kicked_by")

                        try:
                            await consume("default")
                        except Exception as exc:
                            fw = _flood_wait_seconds(exc)
                            if fw is not None:
                                await record_throttle("group_members", fw, str(exc))
                            async with stats_lock:
                                out["errors"].append({
                                    "stage": "group_members",
                                    "dialog_id": int(d.id),
                                    "dialog_name": dialog_label(),
                                    "flood_wait_seconds": fw,
                                    "error_type": type(exc).__name__,
                                    "error": str(exc)[:200],
                                })
                        if management_state["status"] == "pending":
                            filters = []
                            if any(t in (type_info.get("tags") or []) for t in ("group_super", "group_forum")):
                                filters = [
                                    ("admins", ChannelParticipantsAdmins()),
                                    ("banned", ChannelParticipantsBanned(q="")),
                                    ("kicked", ChannelParticipantsKicked(q="")),
                                ]
                            else:
                                management_state["scope_note"] = "普通群没有 channels.GetParticipants 状态筛选；已保留每个 ChatParticipant 原始状态。"
                            for source_filter, participant_filter in filters:
                                try:
                                    await consume(source_filter, participant_filter)
                                except Exception as exc:
                                    management_state.setdefault("errors", []).append({
                                        "stage": "group_member_management",
                                        "source_filter": source_filter,
                                        "error_type": type(exc).__name__,
                                        "error": str(exc)[:300],
                                    })
                            managed_items = [
                                {
                                    "user_id": row.get("id"),
                                    "name": row.get("name"),
                                    "username": row.get("username"),
                                    "categories": row.get("management_categories") or [],
                                    "states": row.get("management_states") or [],
                                }
                                for row in member_map.values()
                            ]
                            management_state.update({
                                "status": "partial" if management_state.get("errors") else "collected",
                                "items": managed_items,
                                "count": len(managed_items),
                            })
                        return list(member_map.values()), management_state

                    emit_dialog_progress(force=True)
                    received=0; traversal_ok=False
                    upper=sel.get('sync_max_ids',{}).get(str(d.id))
                    explicit_ids=sel.get('message_ids',{}).get(str(d.id))
                    if sel["include_messages"]:
                        try:
                            message_options={'ids':explicit_ids} if explicit_ids else dict(limit=msg_limit,min_id=effective_min_id,reverse=resume_from_cursor)
                            if upper is not None and not explicit_ids: message_options['max_id']=upper+1
                            async for m in client.iter_messages(d.id, **message_options):
                                check_cancel()
                                if m is None or type(m).__name__=='MessageEmpty': continue
                                received+=1
                                md = _message_datetime(getattr(m, "date", None))
                                if md:
                                    if date_from and md < date_from:
                                        continue
                                    if date_to and md > date_to:
                                        continue
                                mid = int(getattr(m, "id", 0) or 0)
                                max_message_id = max(max_message_id, mid)
                                async with stats_lock:
                                    new_msgs += 1
                                dialog_msg_count += 1
                                media_kind = _media_kind(m)
                                raw_ref = raw_recorder.record(
                                    "message",
                                    m,
                                    dialog_id=int(d.id),
                                    dialog_name=dialog_label(),
                                    message_id=mid,
                                )
                                rec = _message_to_evidence(m, raw_ref=raw_ref)
                                if not sel.get("include_media_details"):
                                    rec.pop("media_detail", None)
                                if m.media and media_kind in media_types:
                                    dialog_media_seen += 1
                                    if await reserve_media_slot():
                                        pending_media.add(asyncio.create_task(attach_media(rec, m, d.id, m.id)))
                                        if len(pending_media) >= max(1, media_workers * 4):
                                            await flush_pending_media(force_all=False)
                                elif m.media:
                                    if media_kind in sel['requested_media_types'] and media_kind not in media_budget.policy['media_types']:
                                        rec['media_skipped'] = 'excluded_by_storage_policy'
                                    async with stats_lock:
                                        dl_skip += 1
                                messages.append(rec)
                                if dialog_msg_count % 100 == 0 or dialog_media_seen % 20 == 0:
                                    emit_dialog_progress()
                            await flush_pending_media(force_all=True)
                            traversal_ok=True
                        except Exception as exc:
                            fw = _flood_wait_seconds(exc)
                            if fw is not None:
                                await record_throttle("messages", fw, str(exc))
                            async with stats_lock:
                                out["errors"].append({
                                    "stage": "messages",
                                    "dialog_id": int(d.id),
                                    "flood_wait_seconds": fw,
                                    "error": str(exc)[:200],
                                    'error_type':type(exc).__name__,
                                })
                            await flush_pending_media(force_all=True)
                    if not resume_from_cursor: messages.reverse()
                    referenced_messages = await collect_referenced_messages(messages)
                    forum_topics = await collect_forum_topics(messages)
                    scheduled_messages = await collect_scheduled_messages()
                    admin_log = await collect_admin_log()
                    join_requests = await collect_join_requests()
                    invite_history = await collect_invite_history()
                    emit_dialog_progress(force=True)
                    group_members, member_management = await collect_group_members()
                    if group_members:
                        async with stats_lock:
                            out["group_members"].extend(group_members)
                    entity = getattr(d, "entity", None)
                    if me and getattr(entity, "id", None) == getattr(me, "id", None) and _dialog_entity_kind(entity) == "user" and out.get("me_full"):
                        entity_detail = out["me_full"]
                    elif sel.get("include_entity_details") or sel.get("include_profile_photos") or sel.get("include_group_calls"):
                        entity_detail = await collect_entity_detail(
                            entity,
                            context_id=int(d.id),
                            context_name=dialog_label(),
                        )
                    else:
                        entity_detail = {}
                    group_call = await collect_group_call(entity)
                    album_groups = _build_album_groups(messages) if sel.get("include_album_groups") else []
                    dialog_obj = getattr(d, "dialog", None)
                    folder_id = getattr(dialog_obj, "folder_id", None)
                    row = {
                        'traversal':{'min_id':effective_min_id,'max_id':upper,'received':received,'successful':traversal_ok,
                                     'range_exhausted':traversal_ok and (not msg_limit or received<msg_limit or (upper is not None and max_message_id>=upper))},
                        "id": d.id,
                        "name": d.name or str(d.id),
                        "unread": d.unread_count,
                        "is_group": d.is_group,
                        "is_channel": d.is_channel,
                        "dialog_type": type_info["type"],
                        "dialog_type_label": type_info["label"],
                        "dialog_type_tags": type_info["tags"],
                        "dialog_type_tag_labels": type_info["tag_labels"],
                        "cursor": {
                            "resume_applied": resume_from_cursor,
                            "min_id": effective_min_id,
                            "max_message_id": max_message_id,
                        },
                        "messages": messages,
                        "referenced_messages": referenced_messages,
                        "forum_topics": forum_topics,
                        "album_groups": album_groups,
                        "admin_log": admin_log,
                        "join_requests": join_requests,
                        "invite_history": invite_history,
                        "member_management": member_management,
                        "group_call": group_call,
                        "scheduled_messages": scheduled_messages,
                    }
                    if sel.get("include_dialog_folders"):
                        row.update({
                            "folder_id": folder_id,
                            "archived": int(folder_id or 0) == 1,
                            "pinned": bool(getattr(dialog_obj, "pinned", False)),
                            "unread_mark": bool(getattr(dialog_obj, "unread_mark", False)),
                            "view_forum_as_messages": bool(getattr(dialog_obj, "view_forum_as_messages", False)),
                            "dialog_metadata": {
                                "folder_id": folder_id,
                                "pinned": bool(getattr(dialog_obj, "pinned", False)),
                                "unread_mark": bool(getattr(dialog_obj, "unread_mark", False)),
                                "view_forum_as_messages": bool(getattr(dialog_obj, "view_forum_as_messages", False)),
                            },
                        })
                    if entity_detail:
                        row["entity_detail"] = entity_detail
                        row.update(_entity_detail_flat_fields(entity_detail))
                    creator = next((m for m in group_members if m.get("creator")), None)
                    if creator:
                        row["creator_id"] = creator.get("id")
                        row["creator_name"] = creator.get("name") or creator.get("username")
                        row["owner_id"] = creator.get("id")
                        row["owner_name"] = creator.get("name") or creator.get("username")
                    feature_states = {
                        "referenced_messages": referenced_messages,
                        "forum_topics": forum_topics,
                        "admin_log": admin_log,
                        "join_requests": join_requests,
                        "invite_history": invite_history,
                        "member_management": member_management,
                        "group_call": group_call,
                        "scheduled_messages": scheduled_messages,
                    }
                    feature_errors = []
                    for feature, feature_state in feature_states.items():
                        for error in feature_state.get("errors") or []:
                            feature_errors.append({
                                "feature": feature,
                                "dialog_id": int(d.id),
                                "dialog_name": dialog_label(),
                                **error,
                            })
                    if feature_errors:
                        async with stats_lock:
                            out["errors"].extend(feature_errors)
                    return row

            tasks: list[asyncio.Task] = []
            for d, type_info in dialogs:
                tasks.append(asyncio.create_task(process_dialog(d, type_info)))
            try:
                for fut in asyncio.as_completed(tasks):
                    check_cancel()
                    row = await fut
                    if update_cursors:
                        before = json.dumps(cursors.get("dialogs", {}).get(_cursor_dialog_key(row["id"]), {}), sort_keys=True)
                        _update_dialog_cursor(cursors, row["id"], int((row.get("cursor") or {}).get("max_message_id") or 0), acquisition_id)
                        after = json.dumps(cursors.get("dialogs", {}).get(_cursor_dialog_key(row["id"]), {}), sort_keys=True)
                        if before != after:
                            cursor_updates += 1
                    out["dialogs"].append(row)
                    dialogs_done += 1
                    _progress_update(job_id, "messages", dialogs_done, total_dialogs or 1, f"已提取 {dialogs_done}/{total_dialogs} 个会话")
                    _write_json_atomic(paths["progress"], {
                        "phase": "messages",
                        "done": dialogs_done,
                        "total": total_dialogs,
                        "dialogs_done": dialogs_done,
                        "messages": new_msgs,
                        "media": dl_new,
                        "dialog_workers": dialog_workers,
                        "media_workers": media_workers,
                        "throttle_events": out["throttle"]["events"],
                        "cursor_updates": cursor_updates,
                        "time": _now(),
                    })
            except Exception:
                for task in tasks:
                    task.cancel()
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)
                raise

            result = seal("done", "已完成并封存")
            # Commit only after evidence is sealed. A partial/error batch must
            # not move the next request past messages it failed to preserve.
            if update_cursors and not out["errors"] and not out["media"]["errors"]:
                _write_account_cursors(entry, cursors)
        except AcquisitionCancelled as exc:
            out["errors"].append({"stage": "cancelled", "error": str(exc)})
            result = seal("cancelled", "已取消，已封存部分结果")
        except Exception as exc:
            if os.path.isfile(paths['manifest']):
                # A sealed batch is immutable even if its registry/index commit
                # subsequently fails. The directory scan can discover it later.
                raise
            out["errors"].append({"stage": "acquire", "error": str(exc),'error_type':type(exc).__name__})
            result = seal("error", "提取异常，已封存部分结果")
        with _JOB_LOCK:
            job = _JOBS.get(job_id)
            if job:
                job["result"] = result
        return result
    finally:
        if raw_recorder is not None:
            raw_recorder.close()
        await client.disconnect()


def _render_view_md(out: dict[str, Any], stamp: str) -> str:
    lines = [
        f"# Telegram 取证封存 · {out['account']['name']} · {stamp}",
        f"- 账号: {out['me'].get('name', '')} @{out['me'].get('username', '')} ({out['me'].get('phone', '')})",
        f"- UID: {out['me'].get('id', '')}",
        f"- 会话: {out['stats']['dialogs']} · 消息: {out['stats']['messages']} · 媒体: {out['stats']['media']} · 联系人: {out['stats']['contacts']}",
        f"- 扩展证据: Topic {out['stats'].get('forum_topics', 0)} / 楼层 {out['stats'].get('forum_replies', 0)} · 引用补取 {out['stats'].get('referenced_messages', 0)} · 相册 {out['stats'].get('album_groups', 0)} · 管理日志 {out['stats'].get('admin_log_events', 0)}",
        f"- 账号私有数据: 草稿 {out['stats'].get('drafts', 0)} · 文件夹/归档关系 {out['stats'].get('dialog_folders', 0)}",
        "",
    ]
    for dlg in out["dialogs"]:
        tag = dlg.get("dialog_type_label") or ("群" if dlg.get("is_group") else "频道" if dlg.get("is_channel") else "私聊")
        lines.append(f"## {dlg.get('name')} [{tag}]")
        feature_parts = []
        for label, key in (
            ("Topic", "forum_topics"), ("引用", "referenced_messages"), ("管理日志", "admin_log"),
            ("入群申请", "join_requests"), ("邀请", "invite_history"), ("成员状态", "member_management"),
            ("群通话", "group_call"), ("定时消息", "scheduled_messages"),
        ):
            state = dlg.get(key) or {}
            feature_parts.append(f"{label}={state.get('status', '历史未包含')}({state.get('count', 0)})")
        feature_parts.append(f"相册={len(dlg.get('album_groups') or [])}")
        lines.append("- 扩展证据: " + " · ".join(feature_parts))
        for m in dlg["messages"]:
            who = "本机" if m.get("out") else m.get("sender_id")
            body = m.get("text") or (f"[{m['media']}]" if m.get("media") else "")
            if m.get("media_file"):
                body += f"  📎 {os.path.basename(m['media_file'])} sha256={m['media_sha256']}"
            lines.append(f"- {m.get('date', '')[:19]} {who}: {body}")
        lines.append("")
    return "\n".join(lines)


def _render_view_html(out: dict[str, Any], stamp: str) -> str:
    esc = lambda s: html.escape(str(s or ""), quote=True)
    account = out.get("account") or {}
    me = out.get("me") or {}
    dialogs = out.get("dialogs") or []
    stats = out.get("stats") or {}
    media = out.get("media") or {}
    contacts = out.get("contacts") or []
    saved_contacts = out.get("saved_contacts") or []
    frequent_contacts = out.get("frequent_contacts") or []
    sessions = out.get("sessions") or []
    display_name = str(me.get("name") or account.get("name") or "").strip()
    first_name = str(me.get("first_name") or "").strip()
    last_name = str(me.get("last_name") or "").strip()
    if not first_name and not last_name and display_name:
        parts = display_name.split(maxsplit=1)
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else ""
    initials_src = display_name or account.get("name") or "TG"
    initials = "".join([p[:1] for p in re.split(r"\s+", initials_src) if p])[:2].upper() or "TG"
    me_profile_photos = (out.get("me_full") or {}).get("profile_photos") or []
    me_profile_photo = next((p for p in me_profile_photos if isinstance(p, dict) and p.get("media_file")), {})
    phone = str(me.get("phone") or "")
    if phone and not phone.startswith("+"):
        phone = "+" + phone
    dialog_type_counts = stats.get("dialog_types") or {}
    top_dialogs = sorted(dialogs, key=lambda d: len(d.get("messages") or []), reverse=True)[:12]

    def stat_row(icon: str, label: str, value: Any, href: str = "") -> str:
        body = f"<span class='stat-icon'>{esc(icon)}</span><span class='stat-label'>{esc(label)}</span><span class='stat-value'>{esc(value)}</span>"
        if href:
            return f"<a class='stat-row' href='{esc(href)}'>{body}</a>"
        return f"<div class='stat-row'>{body}</div>"

    def media_href(media_file: str) -> str:
        if not media_file:
            return ""
        # result.json stores paths relative to ACCOUNTS_DIR; view.html sits inside the acquisition root.
        # Preserve nested media/profile_photos paths for portable offline viewing.
        normalized = str(media_file).replace("\\", "/")
        marker = "/media/"
        if marker in normalized:
            return "media/" + normalized.rsplit(marker, 1)[1]
        return "media/" + os.path.basename(normalized)

    def initials_for(value: Any, fallback: str = "TG") -> str:
        src = str(value or fallback).strip() or fallback
        return ("".join([p[:1] for p in re.split(r"\s+", src) if p])[:2] or fallback[:2]).upper()

    def date_part(value: Any) -> str:
        raw = str(value or "")
        return raw[:10] or "unknown-date"

    def time_part(value: Any) -> str:
        raw = str(value or "")
        if "T" in raw:
            return raw.split("T", 1)[1][:5]
        return raw[11:16] if len(raw) >= 16 else ""

    def author_for(dlg: dict[str, Any], msg: dict[str, Any]) -> str:
        if msg.get("out"):
            return display_name or account.get("name") or "me"
        if not dlg.get("is_group") and not dlg.get("is_channel"):
            return str(dlg.get("name") or msg.get("sender_id") or "peer")
        return str(msg.get("sender_id") or dlg.get("name") or "peer")

    H = [
        "<!doctype html><html><head><meta charset='utf-8'><style>",
        ":root{--tg:#4ea4df;--ink:#17212b;--muted:#707b86;--line:#dfe5ec;--bubble:#f1f3f6;--out:#dff0ff}",
        "*{box-sizing:border-box} body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',system-ui,sans-serif;max-width:980px;margin:0 auto;padding:0 18px 40px;color:var(--ink);background:#fff}",
        "a{color:inherit;text-decoration:none} .hero{padding:26px 40px 22px;border-bottom:1px solid var(--line)} h1{font-size:28px;margin:0 0 22px;font-weight:700}",
        ".profile{display:grid;grid-template-columns:1fr 1fr 128px;gap:28px;align-items:start}.field{font-size:13px;color:var(--muted);margin-bottom:4px}.val{font-weight:700;font-size:15px;color:#000;margin-bottom:18px}",
        ".avatar{width:112px;height:112px;border-radius:999px;background:var(--tg);color:#fff;font-size:34px;font-weight:700;display:flex;align-items:center;justify-content:center;justify-self:end;object-fit:cover}",
        ".stats{padding:22px 40px}.stat-row{display:grid;grid-template-columns:36px 1fr auto;gap:20px;align-items:center;padding:13px 0;border-bottom:0;color:#111}",
        ".stat-icon{font-size:22px;color:#6f7b85;text-align:center}.stat-label{font-size:18px;font-weight:700}.stat-value{font-size:17px;color:#53606b}",
        ".forensic{margin:8px 40px 24px;padding:14px 16px;border:1px solid #fde7b7;background:#fffaf0;border-radius:12px;color:#72511b;font-size:13px;line-height:1.65}",
        ".typebar{margin:0 40px 20px;display:flex;flex-wrap:wrap;gap:8px}.pill{border:1px solid #bde3ff;background:#eef8ff;color:#0369a1;border-radius:999px;padding:4px 10px;font-size:12px}",
        ".section-title{margin:28px 40px 12px;font-size:19px;font-weight:700}.toc{margin:0 40px 24px;border:1px solid var(--line);border-radius:12px;overflow:hidden}",
        ".toc a{display:grid;grid-template-columns:1fr auto;gap:12px;padding:10px 14px;border-bottom:1px solid var(--line);font-size:14px}.toc a:last-child{border-bottom:0}.toc span:last-child{color:var(--muted)}",
        ".dlg{margin:28px 0 34px;padding:0 0 12px;border-top:1px solid var(--line)}.chat-head{height:60px;display:flex;align-items:center;gap:18px;border-bottom:1px solid var(--line);position:sticky;top:0;background:#fff;z-index:1}.back{font-size:30px;color:#6f7b85}.chat-title{font-size:22px;font-weight:700}.meta{color:var(--muted);font-size:12px}",
        ".tag{display:inline-block;margin-left:.5rem;padding:.15rem .5rem;border-radius:999px;background:#e0f2fe;color:#0369a1;font-size:12px;font-weight:600}",
        ".date-sep{text-align:center;color:#66727d;font-size:13px;margin:26px 0 16px}.msg{display:grid;grid-template-columns:46px 1fr 54px;gap:12px;margin:10px 0;align-items:start}.msg.outgoing .avatar-sm{background:#55a7e3}.avatar-sm{width:40px;height:40px;border-radius:50%;display:flex;align-items:center;justify-content:center;background:#61bd4f;color:white;font-weight:700}.msg-body{min-width:0}.sender{font-size:14px;color:#2385d7;font-weight:700;margin-bottom:3px}.body{font-size:14px;line-height:1.55;white-space:pre-wrap;word-break:break-word}.msg-time{text-align:right;color:#53606b;font-size:13px;padding-top:2px}.reply{border-left:3px solid #b8daf1;padding-left:8px;margin:2px 0 5px;color:#60717f;font-size:13px}.outgoing .reply{border-left-color:#99c9ea}.media{margin-top:8px;font-size:12px}.media img{display:block;max-width:420px;max-height:420px;border-radius:4px;border:1px solid var(--line)}",
        ".evidence{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11px;color:#64748b;margin-top:4px;word-break:break-all}",
        ".features{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0;padding:10px;border:1px solid var(--line);border-radius:10px;background:#f8fafc}.feature{padding:4px 8px;border-radius:999px;background:#fff;border:1px solid #dbe5ed;font-size:11px;color:#475569}.feature b{color:#0f766e}.media audio{width:min(360px,100%)}.media video{display:block;max-width:420px;max-height:420px;border-radius:6px;background:#000}",
        "</style></head><body>",
        "<div class='hero'>",
        "<h1>Exported Data</h1>",
        "<div class='profile'>",
        f"<div><div class='field'>First name</div><div class='val'>{esc(first_name)}</div>"
        f"<div class='field'>Last name</div><div class='val'>{esc(last_name)}</div>"
        f"<div class='field'>Account alias</div><div class='val'>{esc(account.get('name'))}</div></div>",
        f"<div><div class='field'>Phone number</div><div class='val'>{esc(phone)}</div>"
        f"<div class='field'>Telegram UID</div><div class='val'>{esc(me.get('id'))}</div></div>",
        (f"<img class='avatar' src='{esc(media_href(me_profile_photo.get('media_file', '')))}' alt='profile photo'>" if me_profile_photo else f"<div class='avatar'>{esc(initials)}</div>"),
        "</div></div>",
        "<div class='stats'>",
        stat_row("💬", "Chats", stats.get("dialogs", len(dialogs)), "#dialogs"),
        stat_row("👤", "Contacts", stats.get("contacts", len(out.get("contacts") or []))),
        stat_row("⭐", "Frequent contacts", len([d for d in dialogs if len(d.get("messages") or []) >= 20])),
        stat_row("🖼", "Media files", stats.get("media", media.get("downloaded", 0))),
        stat_row("🔔", "Service notifications", dialog_type_counts.get("service_notifications", 0)),
        stat_row("🧾", "Forensic seal", out.get("acquisition_id", "")),
        "</div>",
        "<div class='forensic'>"
        f"取证封存时间：{esc(stamp)}<br>"
        f"案件账号空间：{esc(account.get('account_id'))}<br>"
        f"封存批次：{esc(out.get('acquisition_id'))}<br>"
        "本 HTML 仅为可读视图；司法核验以同目录 request.json / result.json / manifest.json / signature.json / MANIFEST.sha256 为准。"
        "</div>",
    ]
    H.append("<div class='section-title'>Contacts</div>")
    H.append(
        "<div class='forensic'>"
        "If you allow access, your contacts are continuously synced with Telegram. "
        "本区固定 Telegram 服务器返回的联系人、同步手机通讯录联系人和常用联系人；"
        "若接口未返回完整手机通讯录，会在 result.json 的 errors 中保留缺口。"
        "</div>"
    )
    H.append("<div class='typebar'>")
    H.append(f"<span class='pill'>TG 用户联系人 · {esc(stats.get('telegram_contacts', len(contacts)))}</span>")
    H.append(f"<span class='pill'>同步手机联系人 · {esc(stats.get('saved_contacts', len(saved_contacts)))}</span>")
    H.append(f"<span class='pill'>常用联系人 · {esc(stats.get('frequent_contacts', len(frequent_contacts)))}</span>")
    H.append(f"<span class='pill'>Sessions · {esc(stats.get('sessions', len(sessions)))}</span>")
    H.append("</div>")
    if saved_contacts:
        H.append("<div class='toc'>")
        for c in saved_contacts[:200]:
            title = c.get("name") or c.get("phone") or "contact"
            H.append(f"<div class='stat-row'><span class='stat-icon'>☎</span><span class='stat-label'>{esc(title)}</span><span class='stat-value'>{esc(c.get('phone'))}</span></div>")
        if len(saved_contacts) > 200:
            H.append(f"<div class='stat-row'><span></span><span class='stat-label'>其余同步联系人</span><span class='stat-value'>{len(saved_contacts) - 200}</span></div>")
        H.append("</div>")
    if contacts:
        H.append("<div class='toc'>")
        for c in contacts[:200]:
            title = c.get("name") or c.get("username") or c.get("phone") or c.get("id")
            username = ("@" + c["username"]) if c.get("username") else c.get("phone") or ""
            H.append(f"<div class='stat-row'><span class='stat-icon'>👤</span><span class='stat-label'>{esc(title)}</span><span class='stat-value'>{esc(username)}</span></div>")
        if len(contacts) > 200:
            H.append(f"<div class='stat-row'><span></span><span class='stat-label'>其余 TG 联系人</span><span class='stat-value'>{len(contacts) - 200}</span></div>")
        H.append("</div>")
    if frequent_contacts:
        H.append("<div class='section-title'>Frequent contacts</div><div class='toc'>")
        for c in frequent_contacts[:100]:
            title = c.get("title") or c.get("name") or c.get("username") or c.get("id")
            H.append(f"<div class='stat-row'><span class='stat-icon'>⭐</span><span class='stat-label'>{esc(title)}</span><span class='stat-value'>{esc(c.get('category'))} · {esc(c.get('kind'))}</span></div>")
        H.append("</div>")
    if sessions:
        H.append("<div class='section-title'>Sessions</div><div class='toc'>")
        for s in sessions:
            title = " · ".join(x for x in [str(s.get("app_name") or ""), str(s.get("device_model") or ""), str(s.get("platform") or "")] if x) or s.get("hash")
            value = "current" if s.get("current") else str(s.get("date_active") or "")
            H.append(f"<div class='stat-row'><span class='stat-icon'>▤</span><span class='stat-label'>{esc(title)}</span><span class='stat-value'>{esc(value)}</span></div>")
        H.append("</div>")
    if dialog_type_counts:
        H.append("<div class='typebar'>")
        for k, v in sorted(dialog_type_counts.items(), key=lambda kv: (-int(kv[1] or 0), str(kv[0]))):
            H.append(f"<span class='pill'>{esc(k)} · {esc(v)}</span>")
        H.append("</div>")
    if top_dialogs:
        H.append("<div class='section-title'>Top chats</div><div class='toc'>")
        for idx, dlg in enumerate(top_dialogs):
            H.append(f"<a href='#dlg-{idx}'><span>{esc(dlg.get('name'))}</span><span>{len(dlg.get('messages') or [])} messages</span></a>")
        H.append("</div>")
    H.append("<div class='section-title' id='dialogs'>Chats</div>")
    for idx, dlg in enumerate(dialogs):
        tag = dlg.get("dialog_type_label") or ("群" if dlg.get("is_group") else "频道" if dlg.get("is_channel") else "私聊")
        H.append(f"<div class='dlg' id='dlg-{idx}'>")
        H.append(f"<div class='chat-head'><a class='back' href='#dialogs'>‹</a><div><div class='chat-title'>{esc(dlg.get('name'))}</div><div class='meta'>ID {esc(dlg.get('id'))} · {len(dlg.get('messages') or [])} messages <span class='tag'>{esc(tag)}</span></div></div></div>")
        H.append("<div class='features'>")
        for label, key in (
            ("Topic", "forum_topics"), ("引用补全", "referenced_messages"), ("管理日志", "admin_log"),
            ("入群申请", "join_requests"), ("邀请链接", "invite_history"), ("成员状态", "member_management"),
            ("群通话", "group_call"), ("定时消息", "scheduled_messages"),
        ):
            state = dlg.get(key) or {}
            H.append(f"<span class='feature'>{esc(label)} <b>{esc(state.get('count', 0))}</b> · {esc(state.get('status', '历史未包含'))}</span>")
        H.append(f"<span class='feature'>相册 <b>{len(dlg.get('album_groups') or [])}</b> · 边界未知</span>")
        if dlg.get("archived") or dlg.get("pinned") or dlg.get("folder_id") is not None:
            H.append(f"<span class='feature'>{'归档' if dlg.get('archived') else '主列表'} · folder {esc(dlg.get('folder_id', 0))}{' · 置顶' if dlg.get('pinned') else ''}</span>")
        H.append("</div>")
        local_messages = {int(item.get("id")): item for item in dlg.get("messages", []) if item.get("id") is not None}
        for item in (dlg.get("referenced_messages") or {}).get("items") or []:
            if item.get("id") is not None:
                local_messages.setdefault(int(item["id"]), item)
        last_date = ""
        for m in dlg["messages"]:
            cur_date = date_part(m.get("date"))
            if cur_date != last_date:
                H.append(f"<div class='date-sep'>{esc(cur_date)}</div>")
                last_date = cur_date
            cls = "msg outgoing" if m.get("out") else "msg incoming"
            who = author_for(dlg, m)
            body = esc(m.get("text"))
            reply = ""
            if m.get("reply_to_msg_id"):
                target = local_messages.get(int(m.get("reply_to_msg_id")))
                target_text = (target or {}).get("text") or (f"[{(target or {}).get('media')}]" if target else "目标不可得或历史批次未补取")
                reply = f"<div class='reply'>引用消息 #{esc(m.get('reply_to_msg_id'))} · {esc(target_text)}</div>"
            media = ""
            if m.get("media_file"):
                rel = esc(media_href(m["media_file"]))
                detail = m.get("media_detail") or {}
                media_kind = str(detail.get("kind") or m.get("media") or "").lower()
                mime = esc(detail.get("mime_type") or "")
                if media_kind == "video" or re.search(r"\.(mp4|webm|mov|mkv|m4v)$", m["media_file"], re.I):
                    media = f"<div class='media'><video controls preload='metadata' src='{rel}'{' type=' + repr(mime) if mime else ''}></video></div>"
                elif media_kind in {"voice", "audio"} or re.search(r"\.(ogg|oga|mp3|m4a|aac|wav|flac|opus)$", m["media_file"], re.I):
                    media = f"<div class='media'><audio controls preload='metadata' src='{rel}'></audio></div>"
                elif re.search(r"\.(jpg|jpeg|png|webp|gif)$", m["media_file"], re.I):
                    media = f"<div class='media'><img src='{rel}'></div>"
                else:
                    media = f"<div class='media'>📎 <a href='{rel}'>{esc(os.path.basename(m['media_file']))}</a></div>"
                if m.get("media_sha256"):
                    media += f"<div class='evidence'>sha256={esc(m.get('media_sha256'))} · size={esc(m.get('media_size'))}</div>"
            fallback_body = esc("[" + str(m.get("media") or "message") + "]")
            H.append(
                f"<div class='{cls}'>"
                f"<div class='avatar-sm'>{esc(initials_for(who))}</div>"
                f"<div class='msg-body'><div class='sender'>{esc(who)}</div>{reply}<div class='body'>{body or fallback_body}</div>{media}</div>"
                f"<div class='msg-time'>{esc(time_part(m.get('date')))}</div>"
                "</div>"
            )
        H.append("</div>")
    H.append("</body></html>")
    return "\n".join(H)


def _legacy_live_dump(name: str, *, dialog_limit: int = 0, msg_limit: int = 0,
                      dl_media: bool = False, media_cap: int = 0, stamp: str = "",
                      selection: dict[str, Any] | None = None):
    sel = _selection_defaults(selection)
    sel["dialog_limit"] = dialog_limit
    sel["msg_limit"] = msg_limit
    sel["media_cap"] = media_cap
    if dl_media and "media_types" not in sel:
        sel["media_types"] = ["photo", "video", "voice", "audio", "document", "sticker"]
    job = start_acquisition(name, sel)
    job_id = job["job_id"]
    while True:
        cur = get_job(job_id)
        if cur.get("status") in {"done", "error", "cancelled"}:
            if cur.get("status") != "done":
                raise RuntimeError(cur.get("error") or f"acquisition {cur.get('status')}")
            result = cur.get("result") or {}
            return result.get("result") or result
        time.sleep(0.2)


def list_acquisitions(name: str) -> list[dict[str, Any]]:
    try:
        entry = _account_entry(name)
    except Exception:
        return []
    name = entry['name']
    rows_by_id: dict[str, dict[str, Any]] = {}
    for item in entry.get("acquisitions", []):
        row = dict(item)
        row["account_id"] = entry.get("account_id")
        row.setdefault("acquisition_id", item.get("acquisition_id") or "")
        rows_by_id[row["acquisition_id"] or f"registry:{len(rows_by_id)}"] = row
    root = _account_paths(entry)["acquisitions"]
    for path in sorted(glob.glob(os.path.join(root, "*", "result.json")), reverse=True):
        data = _read_json(path, {})
        if not isinstance(data, dict):
            continue
        acq_root = os.path.dirname(path)
        acquisition_id = data.get("acquisition_id") or os.path.basename(acq_root)
        rows_by_id[acquisition_id] = {
            'quality':data.get('quality',{}),
            'seal_sequence':data.get('seal_sequence',0),
            "acquisition_id": acquisition_id,
            "status": data.get("status", "done"),
            "created_at": data.get("created_at"),
            "finished_at": data.get("finished_at"),
            "selection": data.get("selection", {}),
            "dialogs": data.get("stats", {}).get("dialogs", 0),
            "messages": data.get("stats", {}).get("messages", 0),
            "media": data.get("stats", {}).get("media", 0),
            "profile_photos": data.get("stats", {}).get("profile_photo_files", 0),
            "entity_details": data.get("stats", {}).get("full_entity_collected", 0),
            "group_members": data.get("stats", {}).get("group_members", 0),
            "raw_records": int((data.get("raw_capture") or {}).get("records") or 0),
            "raw_capture": data.get("raw_capture", {}),
            "root": _archive_relative(acq_root),
            "request": _archive_relative(os.path.join(acq_root, 'request.json')),
            "result": _archive_relative(path),
            "manifest": _archive_relative(os.path.join(acq_root, 'manifest.json')),
            "view_md": _archive_relative(os.path.join(acq_root, 'view.md')),
            "view_html": _archive_relative(os.path.join(acq_root, 'view.html')),
            "signature": _archive_relative(os.path.join(acq_root, 'signature.json')),
        }
    safe = _safe_component(name)
    legacy_root = os.path.join(ACCOUNTS_DIR, "dumps", safe)
    for path in sorted(glob.glob(os.path.join(legacy_root, "dump_*.json")), reverse=True):
        ts = os.path.basename(path)[5:-5]
        acq_id = f"legacy_{ts}"
        data = _read_json(path, {})
        stats = data.get("stats", {}) if isinstance(data, dict) else {}
        if not stats and isinstance(data, dict):
            dialogs = data.get("dialogs", [])
            stats = {
                "dialogs": len(dialogs) if isinstance(dialogs, list) else 0,
                "messages": sum(len(d.get("messages", [])) for d in dialogs if isinstance(d, dict)),
                "media": sum(1 for d in dialogs if isinstance(d, dict) for m in d.get("messages", []) if isinstance(m, dict) and m.get("media_file")),
            }
        rows_by_id.setdefault(acq_id, {
            "acquisition_id": acq_id,
            "status": "legacy",
            "legacy": True,
            "created_at": data.get("created_at") if isinstance(data, dict) else ts,
            "finished_at": data.get("finished_at") if isinstance(data, dict) else ts,
            "selection": data.get("selection", {}) if isinstance(data, dict) else {},
            "dialogs": stats.get("dialogs", 0),
            "messages": stats.get("messages", 0),
            "media": stats.get("media", 0),
            "group_members": stats.get("group_members", 0),
            "raw_records": 0,
            "raw_capture": {},
            "root": _archive_relative(legacy_root),
            "result": _archive_relative(path),
            "view_md": _archive_relative(os.path.join(legacy_root, f'dump_{ts}.md')),
            "view_html": "",
            "manifest": "",
            "signature": "",
        })
    rows = list(rows_by_id.values())
    rows.sort(key=lambda x: (int(x.get('seal_sequence') or 0),_parse_epoch(x.get('finished_at') or x.get('created_at') or '')), reverse=True)
    return rows


def list_dumps(name: str) -> list[dict]:
    return list_acquisitions(name)


def _legacy_dump_dirs(name: str) -> list[str]:
    safe = _safe_component(name)
    roots = []
    legacy_root = os.path.join(ACCOUNTS_DIR, "dumps", safe)
    if os.path.isdir(legacy_root):
        roots.append(legacy_root)
    try:
        root = _account_paths(_account_entry(name))["acquisitions"]
    except Exception:
        root = ""
    if root and os.path.isdir(root):
        roots.append(root)
    return roots


def _load_result_payload(path: str) -> dict[str, Any]:
    data = _read_json(path, {})
    return data if isinstance(data, dict) else {}


def _message_ocr_text(m: dict[str, Any]) -> str:
    return str(m.get("media_ocr_text") or m.get("ocr_text") or m.get("image_text") or "").strip()


def _message_search_text(m: dict[str, Any]) -> str:
    scalar_text = "\n".join(str(x) for x in (
        m.get("text"),
        m.get("sender_name"),
        m.get("media_file"),
        m.get("media_sha256"),
        m.get("media"),
        m.get("media_type"),
        m.get("service_action_type"),
        m.get("post_author"),
        _message_ocr_text(m),
    ) if x)
    structured_text = "\n".join(
        json.dumps(m.get(field), ensure_ascii=False, sort_keys=True)
        for field in (
            "forward_info", "reply_header", "service_action", "media_metadata",
            "reaction_summary", "entities", "restriction_reason", "factcheck",
        )
        if m.get(field)
    )
    return "\n".join(part for part in (scalar_text, structured_text) if part)


def _tg_search_query_variants(q: str) -> list[dict[str, str]]:
    """Return conservative search variants.

    The first variant is always the exact user query.  Extra variants are marked
    as fuzzy so the UI/report can avoid presenting them as exact evidence.
    """
    raw = str(q or "").strip().lower()
    compact = re.sub(r"\s+", "", raw)
    variants: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(value: str, mode: str) -> None:
        value = value.strip().lower()
        if len(value) < 2 or value in seen:
            return
        seen.add(value)
        variants.append({"query": value, "mode": mode})

    add(raw, "exact")
    if compact != raw:
        add(compact, "compact")
    # Common official-name prefix. Searching “中国农业银行” should surface
    # text/OCR that only contains “农业银行”, but this remains a fuzzy hit.
    if compact.startswith("中国") and len(compact) >= 5:
        add(compact[2:], "prefix_stripped")
    return variants


def _tg_search_match(search_text: str, q: str) -> dict[str, str] | None:
    hay = str(search_text or "").lower()
    hay_compact = re.sub(r"\s+", "", hay)
    for variant in _tg_search_query_variants(q):
        needle = variant["query"]
        if needle in hay or needle in hay_compact:
            return variant
    return None


def _load_ocr_index(result_path: str) -> dict[str, dict[str, Any]]:
    """Load derived OCR sidecar without mutating the sealed result.json."""
    root = os.path.dirname(result_path)
    sidecar = os.path.join(root, "derived", "ocr_index.json")
    data = _read_json(sidecar, {})
    if not isinstance(data, dict):
        return {}
    items = data.get("items", [])
    if not isinstance(items, list):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        dialog_id = item.get("dialog_id")
        message_id = item.get("message_id")
        media_sha256 = item.get("media_sha256")
        if dialog_id is not None and message_id is not None:
            out[f"dm:{dialog_id}:{message_id}"] = item
        if media_sha256:
            out[f"sha:{media_sha256}"] = item
    return out


def _apply_ocr_index(m: dict[str, Any], ocr_index: dict[str, dict[str, Any]], dialog_id: Any) -> None:
    if not ocr_index or _message_ocr_text(m):
        return
    item = ocr_index.get(f"dm:{dialog_id}:{m.get('id')}") or ocr_index.get(f"sha:{m.get('media_sha256')}")
    if not item:
        return
    text = str(item.get("text") or "").strip()
    if text:
        m["media_ocr_text"] = text
        m["media_ocr_engine"] = item.get("engine") or item.get("engine_version") or "tesseract"


def _merge_tg_data(
    name: str,
    *,
    include_messages: bool = True,
    dialog_id: int | None = None,
    include_group_members: bool = True,
    group_member_dialog_id: int | None = None,
) -> dict:
    try:
        entry = _account_entry(name)
    except Exception as exc:
        raise FileNotFoundError(str(exc)) from exc
    me: dict[str, Any] = {}
    me_full: dict[str, Any] = {}
    contacts: dict[int, dict[str, Any]] = {}
    saved_contacts: dict[str, dict[str, Any]] = {}
    frequent_contacts: dict[str, dict[str, Any]] = {}
    group_members: dict[str, dict[str, Any]] = {}
    group_member_keys: set[str] = set()
    group_member_groups: dict[str, dict[str, Any]] = {}
    sessions: dict[str, dict[str, Any]] = {}
    drafts: dict[str, Any] = {}
    dialog_folders: dict[str, Any] = {}
    dialogs: dict[int, dict[str, Any]] = {}
    acquisition_rows = list_acquisitions(name)

    for row in acquisition_rows:
        result_path = _resolve_archive_reference(row["result"])
        data = _load_result_payload(result_path)
        if not data:
            continue
        owner = data.get('account') or {}
        if isinstance(owner, dict):
            if owner.get('account_id') and owner['account_id'] != entry['account_id']:
                raise ValueError('封存记录中的账号编号与当前账号不一致')
            if owner.get('case_id') and owner['case_id'] != entry['case_id']:
                raise ValueError('封存记录中的案件编号与当前案件不一致')
        ocr_index = _load_ocr_index(result_path)
        source_acquisition_id = data.get("acquisition_id") or row.get("acquisition_id")
        if data.get("me") and not me:
            me = data["me"]
        if isinstance(data.get("me_full"), dict) and data.get("me_full") and not me_full:
            me_full = data["me_full"]
        if isinstance(data.get("drafts"), dict) and data.get("drafts") and not drafts:
            drafts = data["drafts"]
        if isinstance(data.get("dialog_folders"), dict) and data.get("dialog_folders") and not dialog_folders:
            dialog_folders = data["dialog_folders"]
        for c in data.get("contacts", []):
            if isinstance(c, dict) and c.get("id") is not None:
                contacts[int(c["id"])] = c
        for c in data.get("saved_contacts", []):
            if isinstance(c, dict):
                key = str(c.get("phone") or c.get("name") or len(saved_contacts))
                saved_contacts[key] = c
        for c in data.get("frequent_contacts", []):
            if isinstance(c, dict):
                key = f"{c.get('kind')}:{c.get('id')}:{c.get('category')}"
                frequent_contacts[key] = c
        for c in data.get("group_members", []):
            if isinstance(c, dict):
                key = f"{c.get('dialog_id')}:{c.get('id') or c.get('username') or c.get('phone') or len(group_member_keys)}"
                member_dialog_id = str(c.get("dialog_id") or "").strip()
                if not member_dialog_id:
                    continue
                if key not in group_member_keys:
                    group_member_keys.add(key)
                    summary = group_member_groups.setdefault(member_dialog_id, {
                        "id": member_dialog_id,
                        "name": c.get("dialog_name") or c.get("group_name") or c.get("chat_name") or member_dialog_id,
                        "count": 0,
                    })
                    summary["count"] = int(summary.get("count") or 0) + 1
                if include_group_members and (
                    group_member_dialog_id is None
                    or int(c.get("dialog_id")) == int(group_member_dialog_id)
                ):
                    source = {
                        "acquisition_id": source_acquisition_id,
                        "finished_at": data.get("finished_at"),
                        "selection": data.get("selection", {}),
                    }
                    clone = dict(c)
                    existing_sources = list((group_members.get(key) or {}).get("sources") or [])
                    clone["sources"] = existing_sources
                    if not any(s.get("acquisition_id") == source_acquisition_id for s in existing_sources):
                        clone["sources"].append(source)
                    group_members[key] = clone
        for s in data.get("sessions", []):
            if isinstance(s, dict):
                key = str(s.get("hash") or len(sessions))
                sessions[key] = s
        for conv in data.get("dialogs", []):
            cid = int(conv.get("id"))
            cur = dialogs.setdefault(cid, {
                "id": cid,
                "name": conv.get("name"),
                "is_group": conv.get("is_group"),
                "is_channel": conv.get("is_channel"),
                "unread": conv.get("unread", 0),
                "messages": {},
                "sources": [],
                "_message_ids": set(),
                "_media_ids": set(),
                "_latest_date": "",
            })
            cur["name"] = conv.get("name") or cur.get("name")
            cur["is_group"] = conv.get("is_group", cur.get("is_group"))
            cur["is_channel"] = conv.get("is_channel", cur.get("is_channel"))
            cur["unread"] = conv.get("unread", cur.get("unread", 0))
            if isinstance(conv.get("entity_detail"), dict) and conv.get("entity_detail") and not cur.get("entity_detail"):
                cur["entity_detail"] = conv.get("entity_detail")
            for key in (
                "dialog_type", "dialog_type_label", "dialog_type_tags", "dialog_type_tag_labels",
                "username", "about", "description", "intro", "notice", "announcement",
                "pinned_message_text", "owner_id", "creator_id", "admin_id",
                "owner_name", "creator_name", "admin_name", "joined_date", "join_date", "date",
                "participants_count", "admins_count", "kicked_count", "banned_count", "online_count",
                "linked_chat_id", "pinned_msg_id", "ttl_period", "slowmode_seconds", "requests_pending",
                "common_chats_count", "birthday", "business_location", "business_work_hours", "location",
                "available_reactions", "hidden_prehistory", "participants_hidden", "can_view_participants",
                "can_view_stats", "can_delete_channel", "noforwards", "profile_photo_count", "profile_photo",
                "folder_id", "archived", "pinned", "unread_mark", "view_forum_as_messages", "dialog_metadata",
                "referenced_messages", "forum_topics", "album_groups", "admin_log", "join_requests",
                "invite_history", "member_management", "group_call", "scheduled_messages",
            ):
                if conv.get(key) not in (None, ""):
                    cur[key] = conv.get(key)
            cur["sources"].append({
                "acquisition_id": source_acquisition_id,
                "finished_at": data.get("finished_at"),
                "selection": data.get("selection", {}),
            })
            for m in conv.get("messages", []):
                if isinstance(m, dict) and m.get("id") is not None:
                    mid = int(m["id"])
                    cur["_message_ids"].add(mid)
                    if m.get("media_file"):
                        cur["_media_ids"].add(str(m.get("media_sha256") or m.get("media_file") or mid))
                    if str(m.get("date") or "") > str(cur.get("_latest_date") or ""):
                        cur["_latest_date"] = m.get("date") or ""
                    if not include_messages and (dialog_id is None or cid != dialog_id):
                        continue
                    existing = cur["messages"].get(mid)
                    if existing:
                        from .tg_quality import content_key, media_identity
                        versions=existing.setdefault('versions',[])
                        if content_key(existing)!=content_key(m) and not any(content_key(v)==content_key(m) for v in versions):
                            versions.append({**m,'acquisition_id':source_acquisition_id,'observed_at':data.get('finished_at')})
                        _apply_ocr_index(existing, ocr_index, cid)
                        sources = existing.setdefault("sources", [])
                        sources.append({
                            "acquisition_id": source_acquisition_id,
                            "finished_at": data.get("finished_at"),
                            "selection": data.get("selection", {}),
                        })
                        if m.get("media_file") and not existing.get("media_file") and media_identity(existing)==media_identity(m):
                            existing["media_file"] = m.get("media_file")
                            existing["media_sha256"] = m.get("media_sha256")
                            existing["media_size"] = m.get("media_size")
                            existing.pop('media_error',None)
                    else:
                        clone = dict(m)
                        _apply_ocr_index(clone, ocr_index, cid)
                        clone["sources"] = [{
                            "acquisition_id": source_acquisition_id,
                            "finished_at": data.get("finished_at"),
                            "selection": data.get("selection", {}),
                        }]
                        cur["messages"][mid] = clone

    out_dialogs = []
    total_msg = 0
    total_media = 0
    for cid, dc in dialogs.items():
        msgs = sorted(dc["messages"].values(), key=lambda x: (x.get("date", ""), x.get("id", 0)))
        msg_n = len(dc.get("_message_ids") or msgs)
        media_n = len(dc.get("_media_ids") or []) if dc.get("_message_ids") else sum(1 for m in msgs if m.get("media_file"))
        total_msg += msg_n
        total_media += media_n
        row = {
            "id": cid,
            "name": dc.get("name"),
            "is_group": dc.get("is_group"),
            "is_channel": dc.get("is_channel"),
            "unread": dc.get("unread", 0),
            "count": msg_n,
            "media": media_n,
            "messages": msgs,
            "sources": dc.get("sources", []),
            "latest_date": (msgs[-1].get("date") if msgs else dc.get("_latest_date", "")),
        }
        for key in (
            "dialog_type", "dialog_type_label", "dialog_type_tags", "dialog_type_tag_labels",
            "username", "about", "description", "intro", "notice", "announcement",
            "pinned_message_text", "owner_id", "creator_id", "admin_id",
            "owner_name", "creator_name", "admin_name", "joined_date", "join_date", "date",
            "participants_count", "admins_count", "kicked_count", "banned_count", "online_count",
            "linked_chat_id", "pinned_msg_id", "ttl_period", "slowmode_seconds", "requests_pending",
            "common_chats_count", "birthday", "business_location", "business_work_hours", "location",
            "available_reactions", "hidden_prehistory", "participants_hidden", "can_view_participants",
            "can_view_stats", "can_delete_channel", "noforwards", "profile_photo_count", "profile_photo",
            "folder_id", "archived", "pinned", "unread_mark", "view_forum_as_messages", "dialog_metadata",
            "referenced_messages", "forum_topics", "album_groups", "admin_log", "join_requests",
            "invite_history", "member_management", "group_call", "scheduled_messages",
        ):
            if dc.get(key) not in (None, ""):
                row[key] = dc.get(key)
        if dialog_id is None:
            for feature_key in (
                "referenced_messages", "forum_topics", "admin_log", "join_requests",
                "invite_history", "member_management", "group_call", "scheduled_messages",
            ):
                if isinstance(row.get(feature_key), dict):
                    row[feature_key] = _compact_collection_state(row[feature_key])
            if isinstance(row.get("album_groups"), list):
                row["album_group_count"] = len(row["album_groups"])
                row["album_groups"] = []
            row["extended_evidence_compacted"] = True
        if isinstance(dc.get("entity_detail"), dict):
            row["entity_detail"] = (
                dc["entity_detail"]
                if dialog_id is not None and int(cid) == int(dialog_id)
                else _compact_entity_detail(dc["entity_detail"])
            )
        out_dialogs.append(row)
    out_dialogs.sort(key=_dialog_sort_key, reverse=True)
    if dialog_id is not None:
        out_dialogs = [d for d in out_dialogs if int(d.get("id")) == int(dialog_id)]
    returned_details = [
        d.get("entity_detail")
        for d in out_dialogs
        if isinstance(d.get("entity_detail"), dict)
    ]
    if me_full:
        returned_details.append(me_full)
    returned_entities: set[tuple[str, str]] = set()
    returned_photos: set[tuple[str, str, str]] = set()
    returned_profile_files = 0
    returned_full_entities = 0
    for detail in returned_details:
        entity = detail.get("entity") if isinstance(detail.get("entity"), dict) else {}
        entity_key = (
            str(detail.get("entity_type") or entity.get("entity_type") or "unknown"),
            str(entity.get("id") or ""),
        )
        if entity_key not in returned_entities and detail.get("status") == "collected":
            returned_full_entities += 1
        returned_entities.add(entity_key)
        for photo in detail.get("profile_photos") or []:
            if not isinstance(photo, dict):
                continue
            key = (
                str(photo.get("entity_type") or entity_key[0]),
                str(photo.get("entity_id") or entity_key[1]),
                str(photo.get("photo_id") if photo.get("photo_id") is not None else photo.get("position")),
            )
            if key not in returned_photos and photo.get("media_file"):
                returned_profile_files += 1
            returned_photos.add(key)
    return {
        "account": _account_summary(entry),
        "me": me,
        "me_full": me_full,
        "contacts": list(contacts.values()),
        "saved_contacts": list(saved_contacts.values()),
        "frequent_contacts": list(frequent_contacts.values()),
        "group_members": list(group_members.values()),
        "group_member_groups": sorted(group_member_groups.values(), key=lambda row: str(row.get("name") or "")),
        "sessions": list(sessions.values()),
        "drafts": drafts,
        "dialog_folders": dialog_folders,
        "dialogs": out_dialogs,
        "acquisitions": acquisition_rows,
        "stats": {
            "dialogs": len(out_dialogs),
            "messages": total_msg,
            "media": total_media,
            "contacts": max(len(saved_contacts), len(contacts)),
            "telegram_contacts": len(contacts),
            "saved_contacts": len(saved_contacts),
            "frequent_contacts": len(frequent_contacts),
            "group_members": len(group_member_keys),
            "sessions": len(sessions),
            "entity_details": len(returned_entities),
            "full_entity_collected": returned_full_entities,
            "profile_photo_metadata": len(returned_photos),
            "profile_photo_files": returned_profile_files,
            "forum_topics": sum(int((d.get("forum_topics") or {}).get("count") or 0) for d in out_dialogs),
            "forum_replies": sum(int((d.get("forum_topics") or {}).get("reply_count") or 0) for d in out_dialogs),
            "referenced_messages": sum(int((d.get("referenced_messages") or {}).get("count") or 0) for d in out_dialogs),
            "album_groups": sum(int(d.get("album_group_count") or len(d.get("album_groups") or [])) for d in out_dialogs),
            "admin_log_events": sum(int((d.get("admin_log") or {}).get("count") or 0) for d in out_dialogs),
            "join_requests": sum(int((d.get("join_requests") or {}).get("count") or 0) for d in out_dialogs),
            "invite_links": sum(int((d.get("invite_history") or {}).get("count") or 0) for d in out_dialogs),
            "invite_usage": sum(int((d.get("invite_history") or {}).get("usage_count") or 0) for d in out_dialogs),
            "managed_members": sum(int((d.get("member_management") or {}).get("count") or 0) for d in out_dialogs),
            "group_call_participants": sum(int((d.get("group_call") or {}).get("count") or 0) for d in out_dialogs),
            "scheduled_messages": sum(int((d.get("scheduled_messages") or {}).get("count") or 0) for d in out_dialogs),
            "drafts": int((drafts or {}).get("count") or 0),
            "dialog_folders": int((dialog_folders or {}).get("count") or 0),
            "acquisitions": len(acquisition_rows),
        },
    }


def qr_status(name: str) -> dict:
    st = _JOBS.get(f"qr:{name}") or {"state": "none"}
    return {k: st.get(k) for k in ("url", "state", "error", "me")}


def qr_start(name: str, *, case_id: str = "", save_path: str = "") -> dict:
    try:
        from telethon.errors import SessionPasswordNeededError
    except Exception as exc:
        return {"state": "error", "error": str(exc)}

    job_key = f"qr:{name}"
    state = {"url": "", "state": "starting", "error": "", "me": None, "_pwd": "",
             "case_id": _safe_component(case_id or "unassigned"), "save_path": save_path}
    _JOBS[job_key] = state

    def worker():
        async def go():
            entry = _account_entry_or_create(name, case_id=case_id, save_path=save_path)
            client = _telethon_client(entry)
            await client.connect()
            try:
                if await client.is_user_authorized():
                    await _qr_finish(client, name, state)
                    return
                qr = await client.qr_login()
                state.update(url=qr.url, state="pending")
                end = time.time() + 240
                while time.time() < end:
                    try:
                        await qr.wait(timeout=15)
                        await _qr_finish(client, name, state)
                        return
                    except asyncio.TimeoutError:
                        await qr.recreate()
                        state["url"] = qr.url
                    except SessionPasswordNeededError:
                        state["state"] = "need_password"
                        for _ in range(120):
                            if state.get("_pwd"):
                                await client.sign_in(password=state["_pwd"])
                                await _qr_finish(client, name, state)
                                return
                            await asyncio.sleep(1)
                        state["state"] = "expired"
                        return
                state["state"] = "expired"
            except Exception as exc:
                state["state"] = "error"
                state["error"] = str(exc)[:200]
            finally:
                await client.disconnect()

        try:
            asyncio.new_event_loop().run_until_complete(go())
        except Exception as exc:
            state["state"] = "error"
            state["error"] = str(exc)[:200]

    threading.Thread(target=worker, daemon=True).start()
    for _ in range(6):
        if state.get("url") or state.get("state") in ("error", "done"):
            break
        time.sleep(0.15)
    return qr_status(name)


async def _qr_finish(client, name: str, st: dict):
    me = await client.get_me()
    meta = {
        "id": me.id,
        "username": me.username,
        **_tg_name_parts(me),
        "phone": me.phone,
    }
    reg = _registry()
    entry = (reg.get(name) if isinstance(reg.get(name), dict) else
             _account_entry_or_create(name, case_id=st.get("case_id", ""), save_path=st.get("save_path", "")))
    _ensure_account(entry)
    from .account_isolation import bind_identity
    bind_identity(entry, me)
    entry.update({
        "name": name,
        "source": "qr",
        "session": _account_paths(entry)["session"],
        "verified": True,
        "status": "active",
        "meta": meta,
        "updated_at": _now(),
    })
    _write_json_atomic(_account_paths(entry)["account_json"], entry)
    _update_account(name, entry)
    st.update(state="done", me=meta)


def qr_password(name: str, password: str) -> dict:
    st = _JOBS.get(f"qr:{name}")
    if st is not None:
        st["_pwd"] = password
    return {"ok": st is not None}


def qr_image_png(name: str) -> bytes:
    import io
    import qrcode

    url = (_JOBS.get(f"qr:{name}") or {}).get("url") or ""
    img = qrcode.make(url or "about:blank")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def live_send_code(name: str, phone: str, *, case_id: str = "", save_path: str = ""):
    return asyncio.run(_live_send_code(name, phone, case_id=case_id, save_path=save_path))


def live_sign_in(name: str, code: str, password: str = ""):
    return asyncio.run(_live_sign_in(name, code, password))


def live_dump(name: str, **kw):
    if "selection" in kw:
        return asyncio.run(_acquire(name, _selection_defaults(kw["selection"]), uuid.uuid4().hex, threading.Event()))
    selection = {
        "include_profile": kw.pop("include_profile", True),
        "include_contacts": kw.pop("include_contacts", True),
        "include_dialogs": kw.pop("include_dialogs", True),
        "include_messages": kw.pop("include_messages", True),
        "media_types": kw.pop("media_types", ["photo", "video", "voice", "audio", "document", "sticker"]),
        "dialog_limit": kw.pop("dialog_limit", 0),
        "msg_limit": kw.pop("msg_limit", 0),
        "media_cap": kw.pop("media_cap", 0),
        "dialog_ids": kw.pop("dialog_ids", []),
        "min_id": kw.pop("min_id", 0),
        "dialog_workers": kw.pop("dialog_workers", 2),
        "media_workers": kw.pop("media_workers", 4),
        "date_from": kw.pop("date_from", ""),
        "date_to": kw.pop("date_to", ""),
    }
    if kw.pop("dl_media", False) is False:
        selection["media_types"] = []
    return asyncio.run(_acquire(name, selection, uuid.uuid4().hex, threading.Event()))


def acquisition_status(job_id: str) -> dict[str, Any]:
    return get_job(job_id)


def acquisition_cancel(job_id: str) -> dict[str, Any]:
    return cancel_acquisition(job_id)


def acquisition_start(name: str, selection: dict[str, Any] | None = None) -> dict[str, Any]:
    return start_acquisition(name, selection)


def dialog_preview(name: str, selection: dict[str, Any] | None = None) -> dict[str, Any]:
    return asyncio.run(_preview_dialogs(name, selection or {}))


def acquisition_list(name: str | None = None) -> list[dict[str, Any]]:
    if name is None:
        rows: list[dict[str, Any]] = []
        for account in list_accounts():
            rows.extend(list_acquisitions(account["name"]))
        rows.sort(key=lambda x: (x.get("finished_at") or x.get("created_at") or ""), reverse=True)
        return rows
    return list_acquisitions(name)


def job_list(name: str | None = None) -> list[dict[str, Any]]:
    return list_jobs(name)


def acquisition_data(
    name: str,
    *,
    include_messages: bool = True,
    dialog_id: int | None = None,
    include_group_members: bool = True,
) -> dict:
    return _merge_tg_data(
        name,
        include_messages=include_messages,
        dialog_id=dialog_id,
        include_group_members=include_group_members,
    )


def acquisition_group_members(
    name: str,
    dialog_id: int,
    *,
    offset: int = 0,
    limit: int = 100,
    q: str = "",
    acquisition_id: str = "",
    member_id: str = "",
    member_name: str = "",
    username: str = "",
    phone: str = "",
    role: str = "",
    status: str = "",
    date: str = "",
) -> dict[str, Any]:
    """Return one group's sealed member rows without sending every group to the browser."""
    offset = max(0, int(offset or 0))
    limit = max(1, min(500, int(limit or 100)))
    data = _merge_tg_data(
        name,
        include_messages=False,
        include_group_members=True,
        group_member_dialog_id=int(dialog_id),
    )
    rows = list(data.get("group_members") or [])
    if acquisition_id:
        rows = [
            row for row in rows
            if any(str(source.get("acquisition_id") or "") == acquisition_id for source in (row.get("sources") or []))
        ]

    group = next(
        (row for row in (data.get("group_member_groups") or []) if str(row.get("id")) == str(dialog_id)),
        {"id": str(dialog_id), "name": str(dialog_id), "count": len(rows)},
    )

    def normalized(row: dict[str, Any]) -> dict[str, str]:
        display_name = str(row.get("name") or "").strip() or " ".join(
            str(row.get(key) or "").strip() for key in ("first_name", "last_name")
        ).strip()
        member_role = "Creator" if row.get("creator") else "Admin" if row.get("admin_rights") else str(row.get("role") or "member")
        member_status = " / ".join(filter(None, (
            "Bot" if row.get("bot") else "",
            "已验证" if row.get("verified") else "",
            "受限" if row.get("restricted") else "",
            "已注销" if row.get("deleted") else "",
        ))) or "普通"
        return {
            "id": str(row.get("id") or ""),
            "name": display_name,
            "username": str(row.get("username") or ""),
            "phone": str(row.get("phone") or ""),
            "role": member_role,
            "status": member_status,
            "date": str(row.get("date") or ""),
        }

    query = str(q or "").strip().lower()
    field_filters = {
        "id": str(member_id or "").strip().lower(),
        "name": str(member_name or "").strip().lower(),
        "username": str(username or "").strip().lower(),
        "phone": str(phone or "").strip().lower(),
        "role": str(role or "").strip().lower(),
        "status": str(status or "").strip().lower(),
        "date": str(date or "").strip().lower(),
    }

    filtered: list[dict[str, Any]] = []
    bot_count = 0
    abnormal_count = 0
    for row in rows:
        if row.get("bot"):
            bot_count += 1
        if row.get("restricted") or row.get("deleted"):
            abnormal_count += 1
        fields = normalized(row)
        if query and query not in "\n".join(fields.values()).lower():
            continue
        if any(needle and needle not in fields[key].lower() for key, needle in field_filters.items()):
            continue
        filtered.append(row)

    return {
        "account": data.get("account"),
        "group": group,
        "items": filtered[offset:offset + limit],
        "offset": offset,
        "limit": limit,
        "total": len(rows),
        "filtered_total": len(filtered),
        "stats": {
            "members": len(rows),
            "bots": bot_count,
            "abnormal": abnormal_count,
        },
    }


def acquisition_dialog_data(name: str, dialog_id: int) -> dict:
    data = _merge_tg_data(name, include_messages=False, dialog_id=int(dialog_id), include_group_members=False)
    dialogs = data.get("dialogs") or []
    if not dialogs:
        raise FileNotFoundError(f"dialog not found: {name} / {dialog_id}")
    return {"dialog": dialogs[0], "account": data.get("account"), "me": data.get("me"), "acquisitions": data.get("acquisitions", [])}


def acquisition_message_context(
    name: str,
    dialog_id: int,
    message_id: int,
    *,
    before: int = 40,
    after: int = 40,
    acquisition_id: str = "",
) -> dict:
    """Return a small original-message context window for fast search jumps."""
    if acquisition_id:
        # A batch link must show that observation, never the latest merged
        # version carrying the same message ID from an older source.
        from . import account_isolation as iso
        entry = iso.lookup(name)
        row = acquisition_record(name, acquisition_id)
        path = iso.owned_file(entry, _resolve_archive_reference(row['result']))
        original = _load_result_payload(str(path))
        owner = original.get('account') or {}
        if (owner.get('account_id') and owner['account_id']!=entry['account_id']) or (owner.get('case_id') and owner['case_id']!=entry['case_id']):
            raise ValueError('封存记录归属异常')
        exact = next((d for d in original.get('dialogs',[]) if int(d['id'])==int(dialog_id)),{})
        payload = {'dialog':exact,'account':_account_summary(entry),'me':original.get('me'),'acquisitions':[row]}
    else:
        payload = acquisition_dialog_data(name, int(dialog_id))
    dialog = dict(payload.get("dialog") or {})
    messages = list(dialog.get("messages") or [])
    if not messages:
        raise FileNotFoundError(f"message context not found: {name} / {dialog_id} / {message_id}")
    messages.sort(key=lambda x: (str(x.get("date") or ""), int(x.get("id") or 0)))
    target_idx = next((i for i, m in enumerate(messages) if int(m.get("id") or 0) == int(message_id)), -1)
    if target_idx < 0:
        raise FileNotFoundError(f"message not found: {name} / {dialog_id} / {message_id}")
    before = max(0, min(int(before), 200))
    after = max(0, min(int(after), 200))
    start = max(0, target_idx - before)
    end = min(len(messages), target_idx + after + 1)
    window = messages[start:end]
    dialog["messages"] = window
    dialog["context_window"] = {
        "target_message_id": int(message_id),
        "target_index": target_idx,
        "start_index": start,
        "end_index": end - 1,
        "returned": len(window),
        "total_in_scope": len(messages),
        "before": before,
        "after": after,
        "acquisition_id": acquisition_id,
    }
    return {
        "dialog": dialog,
        "account": payload.get("account"),
        "me": payload.get("me"),
        "acquisitions": payload.get("acquisitions", []),
    }


def acquisition_record(name: str, acquisition_id: str) -> dict:
    rows = acquisition_list(name)
    for row in rows:
        if str(row.get("acquisition_id")) == str(acquisition_id):
            return row
    raise FileNotFoundError(f"acquisition not found: {name} / {acquisition_id}")


def export_acquisition_bundle(name: str, acquisition_id: str) -> bytes:
    import io
    import zipfile

    row = acquisition_record(name, acquisition_id)
    buf = io.BytesIO()
    manifest = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        if row.get("legacy"):
            for key, arc in (("result", "result.json"), ("view_md", "view.md")):
                rel = row.get(key) or ""
                fp = _resolve_archive_reference(rel)
                if os.path.isfile(fp):
                    z.write(fp, arc)
                    manifest.append(f"{_sha256_file(fp)}  {arc}")
            z.writestr("BUNDLE_MANIFEST.sha256", "\n".join(manifest) + "\n")
            return buf.getvalue()
        root = _resolve_archive_reference(row["root"])
        for rel in ("request.json", "progress.json", "result.json", "quality.json", "view.md", "view.html", "manifest.json", "signature.json", "MANIFEST.sha256"):
            fp = os.path.join(root, rel)
            if not os.path.isfile(fp):
                continue
            arc = rel
            z.write(fp, arc)
            manifest.append(f"{_sha256_file(fp)}  {arc}")
        for evidence_dir_name in ("media", "raw", "derived"):
            evidence_root = os.path.join(root, evidence_dir_name)
            if not os.path.isdir(evidence_root):
                continue
            for r, _dd, files in os.walk(evidence_root):
                for fn in files:
                    fp = os.path.join(r, fn)
                    arc = evidence_dir_name + "/" + os.path.relpath(fp, evidence_root).replace("\\", "/")
                    z.write(fp, arc)
                    manifest.append(f"{_sha256_file(fp)}  {arc}")
        z.writestr("BUNDLE_MANIFEST.sha256", "\n".join(manifest) + "\n")
    return buf.getvalue()


def acquisition_search(name: str, q: str, limit: int = 500, acquisition_id: str = "") -> dict:
    if not q.strip():
        return {"hits": [], "total": 0}
    data = _merge_tg_data(name)
    hits = []
    for dlg in data["dialogs"]:
        for m in dlg["messages"]:
            if acquisition_id and not any(s.get("acquisition_id") == acquisition_id for s in m.get("sources", [])):
                continue
            search_text = _message_search_text(m)
            matched = _tg_search_match(search_text, q)
            if matched:
                hits.append({
                    "dialog_id": dlg["id"],
                    "dialog": dlg["name"],
                    "id": m["id"],
                    "date": m.get("date", ""),
                    "out": m.get("out"),
                    "sender_id": m.get("sender_id"),
                    "sender_name": m.get("sender_name", ""),
                    "direction_unknown": bool(m.get("direction_unknown")),
                    "official_source": m.get("official_source"),
                    "text": m.get("text", ""),
                    "media_ocr_text": _message_ocr_text(m),
                    "media_file": m.get("media_file", ""),
                    "media_sha256": m.get("media_sha256", ""),
                    "media_size": m.get("media_size", 0),
                    "sources": m.get("sources", []),
                    "matched_query": matched.get("query", ""),
                    "match_mode": matched.get("mode", "exact"),
                })
    hits.sort(key=lambda h: h.get("date", ""), reverse=True)
    return {"hits": hits[:limit], "total": len(hits)}


_SENSITIVE_KIND_LABELS: dict[str, str] = {
    "id_card": "中国居民身份证号码",
    "mobile": "中国大陆手机号",
    "bank_card": "银行卡号",
}
_CHINESE_ID_RE = re.compile(
    r"(?<![0-9A-Za-z])([1-9]\d{5}(?:18|19|20)\d{2}(?:0[1-9]|1[0-2])"
    r"(?:0[1-9]|[12]\d|3[01])\d{3}[0-9Xx])(?![0-9A-Za-z])"
)
_CHINESE_MOBILE_RE = re.compile(
    r"(?<!\d)(?:(?:\+|00)?86[\s-]*)?(1[3-9](?:[\s-]*\d){9})(?!\d)"
)
_BANK_CARD_RE = re.compile(r"(?<!\d)(\d(?:[ -]?\d){15,18})(?!\d)")
_CHINESE_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_CHINESE_ID_CHECKSUM = "10X98765432"


def _is_valid_chinese_id(value: str) -> bool:
    """Validate an 18-character PRC resident ID date and checksum.

    This validates the identifier structure only.  It does not establish that
    the number was issued to, or is controlled by, a particular person.
    """
    normalized = str(value or "").strip().upper()
    if not re.fullmatch(r"[1-9]\d{16}[0-9X]", normalized):
        return False
    try:
        birth = datetime.strptime(normalized[6:14], "%Y%m%d").date()
    except ValueError:
        return False
    if birth.year < 1800 or birth > datetime.now().date():
        return False
    checksum_index = sum(int(normalized[i]) * _CHINESE_ID_WEIGHTS[i] for i in range(17)) % 11
    return normalized[-1] == _CHINESE_ID_CHECKSUM[checksum_index]


def _looks_like_chinese_id_shape(value: str) -> bool:
    normalized = re.sub(r"\D", "", str(value or ""))
    if len(normalized) != 18 or normalized[0] == "0":
        return False
    try:
        datetime.strptime(normalized[6:14], "%Y%m%d")
    except ValueError:
        return False
    return True


def _passes_luhn(value: str) -> bool:
    digits = re.sub(r"\D", "", str(value or ""))
    if not 16 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    total = 0
    parity = len(digits) % 2
    for index, char in enumerate(digits):
        digit = int(char)
        if index % 2 == parity:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _find_sensitive_identifiers(text: str) -> list[dict[str, Any]]:
    """Return validated identifier candidates from one evidence text field.

    Repeated appearances of the same normalized value in one field are counted
    but emitted once.  The caller keeps occurrences from different messages or
    evidence fields separate so evidentiary provenance is never collapsed.
    """
    source = str(text or "")
    found: dict[tuple[str, str], dict[str, Any]] = {}

    def add(kind: str, value: str, matched_text: str, validation: str) -> None:
        key = (kind, value)
        if key in found:
            found[key]["occurrences_in_field"] += 1
            return
        found[key] = {
            "type": kind,
            "type_label": _SENSITIVE_KIND_LABELS[kind],
            "value": value,
            "matched_text": matched_text,
            "validation": validation,
            "occurrences_in_field": 1,
        }

    for match in _CHINESE_ID_RE.finditer(source):
        value = match.group(1).upper()
        if _is_valid_chinese_id(value):
            add("id_card", value, match.group(0), "18位格式、出生日期与校验码通过")

    for match in _CHINESE_MOBILE_RE.finditer(source):
        value = re.sub(r"\D", "", match.group(1))
        if len(value) == 11:
            add("mobile", value, match.group(0), "中国大陆11位手机号格式与数字边界通过")

    for match in _BANK_CARD_RE.finditer(source):
        value = re.sub(r"\D", "", match.group(1))
        # A malformed resident-ID-shaped number must not silently change type
        # and become a bank-card finding.
        if _looks_like_chinese_id_shape(value):
            continue
        if _passes_luhn(value):
            add("bank_card", value, match.group(0), "16至19位格式与Luhn校验通过")

    return list(found.values())


def sensitive_findings_for_account(
    name: str,
    *,
    kind: str = "all",
    q: str = "",
    acquisition_id: str = "",
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    """Discover validated sensitive-identifier candidates in sealed TG data.

    The scan is read-only and covers both message text and locally-derived OCR
    text.  A hit is an observed string candidate, not a conclusion about the
    identifier owner.  Every hit retains account/dialog/message/acquisition
    provenance for manual verification against the sealed acquisition.
    """
    selected_kind = str(kind or "all").strip().lower()
    if selected_kind not in {"all", *_SENSITIVE_KIND_LABELS.keys()}:
        raise ValueError(f"不支持的敏感标识类型: {selected_kind}")
    safe_offset = max(0, int(offset or 0))
    safe_limit = int(limit or 0)
    if safe_limit > 0:
        safe_limit = min(safe_limit, 500)
    needle = str(q or "").strip().casefold()

    data = _merge_tg_data(name, include_group_members=False)
    account = data.get("account") if isinstance(data.get("account"), dict) else {}
    findings: list[dict[str, Any]] = []
    scanned_messages: set[tuple[str, str]] = set()
    scanned_ocr_messages: set[tuple[str, str]] = set()
    matched_messages: set[tuple[str, str]] = set()

    for dialog in data.get("dialogs", []):
        dialog_id = dialog.get("id")
        for message in dialog.get("messages", []):
            source_records = [s for s in message.get("sources", []) if isinstance(s, dict)]
            if acquisition_id:
                source_records = [
                    s for s in source_records
                    if str(s.get("acquisition_id") or "") == str(acquisition_id)
                ]
                if not source_records:
                    continue
            message_key = (str(dialog_id), str(message.get("id")))
            scanned_messages.add(message_key)
            field_values = (
                ("message_text", str(message.get("text") or "")),
                ("media_ocr_text", _message_ocr_text(message)),
            )
            if field_values[1][1]:
                scanned_ocr_messages.add(message_key)
            for source_field, field_text in field_values:
                if not field_text:
                    continue
                for candidate in _find_sensitive_identifiers(field_text):
                    if selected_kind != "all" and candidate["type"] != selected_kind:
                        continue
                    acquisition_ids = sorted({
                        str(s.get("acquisition_id")) for s in source_records
                        if s.get("acquisition_id")
                    })
                    identity = "\x1f".join((
                        str(account.get("account_id") or name),
                        str(dialog_id),
                        str(message.get("id")),
                        source_field,
                        candidate["type"],
                        candidate["value"],
                    ))
                    finding = {
                        **candidate,
                        "finding_id": hashlib.sha256(identity.encode("utf-8", "replace")).hexdigest(),
                        "case_id": account.get("case_id") or "unassigned",
                        "account_name": account.get("name") or name,
                        "account_id": account.get("account_id") or "",
                        "dialog_id": dialog_id,
                        "dialog_name": dialog.get("name") or str(dialog_id),
                        "dialog_type": dialog.get("dialog_type") or "",
                        "dialog_type_label": dialog.get("dialog_type_label") or "",
                        "message_id": message.get("id"),
                        "message_date": message.get("date") or "",
                        "direction": "unknown" if message.get("direction_unknown") else "out" if message.get("out") else "in",
                        "sender_id": message.get("sender_id"),
                        "message_text": str(message.get("text") or ""),
                        "media_ocr_text": _message_ocr_text(message),
                        "source_field": source_field,
                        "source_acquisition_ids": acquisition_ids,
                        "sources": source_records,
                    }
                    searchable = "\n".join(str(finding.get(field) or "") for field in (
                        "value", "type_label", "dialog_name", "dialog_type_label",
                        "message_id", "sender_id", "message_text", "media_ocr_text",
                    )).casefold()
                    if needle and needle not in searchable:
                        continue
                    findings.append(finding)
                    matched_messages.add(message_key)

    findings.sort(
        key=lambda row: (
            str(row.get("message_date") or ""),
            str(row.get("dialog_id") or ""),
            int(row.get("message_id") or 0),
            str(row.get("source_field") or ""),
            str(row.get("type") or ""),
        ),
        reverse=True,
    )
    by_type = {key: 0 for key in _SENSITIVE_KIND_LABELS}
    by_source_field = {"message_text": 0, "media_ocr_text": 0}
    for finding in findings:
        by_type[finding["type"]] += 1
        by_source_field[finding["source_field"]] += 1
    total = len(findings)
    page = findings[safe_offset:] if safe_limit <= 0 else findings[safe_offset:safe_offset + safe_limit]
    return {
        "account": account,
        "scan_scope": {
            "acquisition_id": acquisition_id or "",
            "type": selected_kind,
            "query": str(q or ""),
            "source_fields": ["message_text", "media_ocr_text"],
            "method": "deterministic_regex_plus_checksum",
        },
        "summary": {
            "messages_scanned": len(scanned_messages),
            "ocr_messages_scanned": len(scanned_ocr_messages),
            "matched_messages": len(matched_messages),
            "findings": total,
            "unique_values": len({(row["type"], row["value"]) for row in findings}),
            "by_type": by_type,
            "by_source_field": by_source_field,
        },
        "offset": safe_offset,
        "limit": safe_limit,
        "total": total,
        "findings": page,
        "notice": "命中仅表示封存文本或OCR中出现通过格式校验的候选标识，不等同于号码归属或身份认定。",
    }


def sensitive_findings_json(name: str, *, kind: str = "all", q: str = "", acquisition_id: str = "") -> bytes:
    payload = sensitive_findings_for_account(
        name,
        kind=kind,
        q=q,
        acquisition_id=acquisition_id,
        offset=0,
        limit=0,
    )
    payload["exported_at"] = _now()
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def build_ocr_index(name: str, acquisition_id: str = "", lang: str = "", force: bool = False, limit: int = 0, timeout: int = 60) -> dict:
    """Build a derived local OCR sidecar for image media.

    This intentionally does not mutate result.json / manifest.json / signature.json.
    OCR text is derived evidence and is loaded by _merge_tg_data() from
    derived/ocr_index.json.
    """
    import ocr_runtime
    try:
        engine, lang = ocr_runtime.require(lang)
    except ValueError as exc:
        return {"status": "error", "error": str(exc), "items": 0, "acquisitions": []}
    version = engine['version']

    rows = []
    total_items = 0
    for row in list_acquisitions(name):
        acq_id = str(row.get("acquisition_id") or "")
        if acquisition_id and acq_id != acquisition_id:
            continue
        if row.get("legacy"):
            continue
        result_path = _resolve_archive_reference(row.get("result", ""))
        acq_root = os.path.dirname(result_path)
        if not os.path.isfile(result_path) or not os.path.isdir(acq_root):
            continue
        derived_dir = os.path.join(acq_root, "derived")
        sidecar = os.path.join(derived_dir, "ocr_index.json")
        if os.path.isfile(sidecar) and not force:
            existing = _read_json(sidecar, {})
            count = len(existing.get("items", [])) if isinstance(existing, dict) and isinstance(existing.get("items"), list) else 0
            total_items += count
            rows.append({"acquisition_id": acq_id, "status": "exists", "items": count,
                         "errors": int(existing.get("errors", 0)) if isinstance(existing, dict) else 0,
                         "path": _archive_relative(sidecar)})
            continue

        data = _load_result_payload(result_path)
        items: list[dict[str, Any]] = []
        errors = 0
        scanned = 0
        stop = False
        for dlg in data.get("dialogs", []):
            dialog_id = dlg.get("id")
            for m in dlg.get("messages", []):
                if limit and total_items + len(items) >= limit:
                    stop = True
                    break
                media_file = str(m.get("media_file") or "")
                if not media_file or not re.search(r"\.(jpg|jpeg|png|webp|bmp|tif|tiff)$", media_file, re.I):
                    continue
                fp = _resolve_archive_reference(media_file)
                if not os.path.isfile(fp):
                    errors += 1
                    items.append({
                        "dialog_id": dialog_id,
                        "dialog": dlg.get("name"),
                        "message_id": m.get("id"),
                        "date": m.get("date"),
                        "media_file": media_file,
                        "media_sha256": m.get("media_sha256"),
                        "engine": "tesseract", "engine_source": "bundled",
                        "engine_version": version,
                        "lang": lang,
                        "text": "",
                        "error": "media file missing",
                    })
                    continue
                scanned += 1
                try:
                    text = ocr_runtime.recognize(fp, lang, timeout)
                    err = ""
                    items.append({
                        "dialog_id": dialog_id,
                        "dialog": dlg.get("name"),
                        "message_id": m.get("id"),
                        "date": m.get("date"),
                        "media_file": media_file,
                        "media_sha256": m.get("media_sha256") or _sha256_file(fp),
                        "media_size": os.path.getsize(fp),
                        "engine": "tesseract", "engine_source": "bundled",
                        "engine_version": version,
                        "lang": lang,
                        "text": text,
                        "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest() if text else "",
                        "error": err,
                    })
                except Exception as exc:
                    errors += 1
                    items.append({
                        "dialog_id": dialog_id,
                        "dialog": dlg.get("name"),
                        "message_id": m.get("id"),
                        "date": m.get("date"),
                        "media_file": media_file,
                        "media_sha256": m.get("media_sha256"),
                        "engine": "tesseract", "engine_source": "bundled",
                        "engine_version": version,
                        "lang": lang,
                        "text": "",
                        "error": str(exc)[:300],
                    })
            if stop:
                break

        _ensure_dir(derived_dir)
        out = {
            "schema_version": 1,
            "kind": "telegram_media_ocr_index",
            "created_at": _now(),
            "account": name,
            "acquisition_id": acq_id,
            "source_result": _archive_relative(result_path),
            "source_result_sha256": _sha256_file(result_path),
            "engine": "tesseract", "engine_source": "bundled",
            "engine_version": version,
            "lang": lang,
            "scanned": scanned,
            "errors": errors,
            "items": items,
        }
        _write_json_atomic(sidecar, out)
        hash_path = os.path.join(derived_dir, "OCR_INDEX.sha256")
        _write_text_atomic(hash_path, f"{_sha256_file(sidecar)}  ocr_index.json\n")
        total_items += len(items)
        rows.append({"acquisition_id": acq_id, "status": "built", "items": len(items), "scanned": scanned, "errors": errors, "path": _archive_relative(sidecar)})
        if stop:
            break
    return {"status": "ok", "engine": "tesseract", "engine_source": "bundled", "engine_version": version, "lang": lang, "items": total_items, "acquisitions": rows}


def export_bundle(name: str) -> bytes:
    import io
    import zipfile

    data = _merge_tg_data(name)
    entry = _account_entry(name)
    buf = io.BytesIO()
    manifest = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        jd = json.dumps(data, ensure_ascii=False, indent=2)
        z.writestr("data.json", jd)
        manifest.append(f"{hashlib.sha256(jd.encode()).hexdigest()}  data.json")
        html = _render_view_html({
            "account": data["account"],
            "me": data["me"],
            "dialogs": data["dialogs"],
            "stats": data["stats"],
        }, _now_stamp())
        z.writestr("report.html", html)
        manifest.append(f"{hashlib.sha256(html.encode()).hexdigest()}  report.html")
        for row in data.get("acquisitions", []):
            acq_id = _safe_component(row.get("acquisition_id") or "unknown")
            if row.get("legacy"):
                for key, arc_name in (("result", "result.json"), ("view_md", "view.md")):
                    rel = row.get(key) or ""
                    fp = _resolve_archive_reference(rel)
                    if os.path.isfile(fp):
                        arc = f"acquisitions/{acq_id}/{arc_name}"
                        z.write(fp, arc)
                        manifest.append(f"{_sha256_file(fp)}  {arc}")
                continue
            acq_root = _resolve_archive_reference(row.get("root", ""))
            if not os.path.isdir(acq_root):
                continue
            for r, _dd, files in os.walk(acq_root):
                for fn in files:
                    fp = os.path.join(r, fn)
                    rel = os.path.relpath(fp, acq_root).replace("\\", "/")
                    arc = f"acquisitions/{acq_id}/{rel}"
                    z.write(fp, arc)
                    manifest.append(f"{_sha256_file(fp)}  {arc}")
        z.writestr("MANIFEST.sha256", "\n".join(manifest) + "\n")
    return buf.getvalue()


def revoke_account(name: str) -> dict:
    from .account_isolation import remove_credentials
    return remove_credentials(name)


if __name__ == "__main__":
    import sys

    if len(sys.argv) >= 2 and sys.argv[1] == "list":
        print(json.dumps(list_accounts(), ensure_ascii=False, indent=2))
    elif len(sys.argv) >= 5 and sys.argv[1] == "import":
        print(import_authkey(sys.argv[2], int(sys.argv[3]), sys.argv[4]))
    elif len(sys.argv) >= 3 and sys.argv[1] == "dump":
        print(json.dumps(live_dump(sys.argv[2]), ensure_ascii=False, indent=2)[:3000])
    else:
        print("用法: list | import <name> <dc_id> <authkey_hex> | dump <name>")
