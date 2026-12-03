"""Ed25519 seals for investigation manifests.

Hashes detect accidental corruption only while every pointer remains trusted.
This module adds an asymmetric signature and pins verification to the platform
public key, so rewriting a report plus all adjacent hash fields is detectable.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KEY_DIR = Path(os.environ["PACKAGETRACE_TG_DATA"]) / "keys"


def _paths() -> tuple[Path, Path]:
    private = Path(os.environ.get(
        "PACKAGETRACE_TG_EVIDENCE_SIGNING_KEY", str(DEFAULT_KEY_DIR / "evidence_ed25519.pem")))
    public = Path(os.environ.get(
        "PACKAGETRACE_TG_EVIDENCE_PUBLIC_KEY", str(DEFAULT_KEY_DIR / "evidence_ed25519.pub.pem")))
    return private, public


def _public_bytes(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _fingerprint(public_bytes: bytes) -> str:
    return hashlib.sha256(public_bytes).hexdigest()


def _atomic_create(path: Path, data: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except Exception:
        path.unlink(missing_ok=True)
        raise


def _load_or_create_private() -> Ed25519PrivateKey:
    private_path, public_path = _paths()
    try:
        raw = private_path.read_bytes()
    except FileNotFoundError:
        key = Ed25519PrivateKey.generate()
        raw = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        try:
            _atomic_create(private_path, raw, 0o600)
        except FileExistsError:
            raw = private_path.read_bytes()
    key = serialization.load_pem_private_key(raw, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("证据签名私钥不是 Ed25519")
    public_bytes = _public_bytes(key.public_key())
    try:
        _atomic_create(public_path, public_bytes, 0o444)
    except FileExistsError:
        if public_path.read_bytes() != public_bytes:
            raise ValueError("固定公钥与签名私钥不匹配")
    return key


def sign_file(path: str) -> dict[str, Any]:
    payload = Path(path).read_bytes()
    key = _load_or_create_private()
    public_bytes = _public_bytes(key.public_key())
    return {
        "schema_version": 1,
        "algorithm": "Ed25519",
        "signed_file_sha256": hashlib.sha256(payload).hexdigest(),
        "public_key_sha256": _fingerprint(public_bytes),
        "public_key_pem": public_bytes.decode("ascii"),
        "signature_base64": base64.b64encode(key.sign(payload)).decode("ascii"),
        "signed_at": datetime.now(timezone.utc).isoformat(),
    }


def ensure_key() -> dict[str, str]:
    """Initialize the deployment keypair and return non-secret identity data."""
    key = _load_or_create_private()
    private_path, public_path = _paths()
    public_bytes = _public_bytes(key.public_key())
    return {"private_key_path": str(private_path),
            "public_key_path": str(public_path),
            "public_key_sha256": _fingerprint(public_bytes)}


def verify_file(path: str, signature_path: str) -> dict[str, Any]:
    errors: list[str] = []
    try:
        payload = Path(path).read_bytes()
        signature = json.loads(Path(signature_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"valid": False, "errors": [f"签名制品不可读取: {exc}"]}
    if signature.get("algorithm") != "Ed25519" or signature.get("schema_version") != 1:
        errors.append("签名算法或 schema_version 无效")
    actual_hash = hashlib.sha256(payload).hexdigest()
    if actual_hash != str(signature.get("signed_file_sha256") or "").lower():
        errors.append("被签文件 SHA256 与签名记录不一致")
    embedded = str(signature.get("public_key_pem") or "").encode("ascii", errors="ignore")
    _, pinned_path = _paths()
    try:
        pinned = pinned_path.read_bytes()
    except OSError as exc:
        errors.append(f"平台固定公钥不可读取: {exc}")
        pinned = b""
    if pinned and embedded != pinned:
        errors.append("签名内公钥与平台固定公钥不一致")
    if embedded and _fingerprint(embedded) != str(signature.get("public_key_sha256") or "").lower():
        errors.append("公钥指纹不一致")
    if not errors:
        try:
            public = serialization.load_pem_public_key(embedded)
            if not isinstance(public, Ed25519PublicKey):
                raise ValueError("不是 Ed25519 公钥")
            public.verify(base64.b64decode(signature["signature_base64"], validate=True), payload)
        except Exception as exc:
            errors.append(f"Ed25519 签名验证失败: {exc}")
    return {"valid": not errors, "errors": errors,
            "signed_file_sha256": actual_hash,
            "public_key_sha256": str(signature.get("public_key_sha256") or "")}
