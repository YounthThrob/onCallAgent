"""敏感字段对称加密与手机号脱敏工具（Fernet）"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Sequence

from cryptography.fernet import Fernet

from app.config import config


def _get_fernet() -> Fernet:
    raw_key = (config.contact_encryption_key or "").strip()
    if raw_key:
        return Fernet(raw_key.encode("utf-8"))
    derived = base64.urlsafe_b64encode(
        hashlib.sha256(config.auth_jwt_secret.encode("utf-8")).digest()
    )
    return Fernet(derived)


def encrypt_phone_numbers(phones: Sequence[str]) -> str:
    normalized = [str(p).strip() for p in phones if str(p).strip()]
    token = _get_fernet().encrypt(json.dumps(normalized).encode("utf-8"))
    return token.decode("utf-8")


def decrypt_phone_numbers(ciphertext: str) -> list[str]:
    if not ciphertext:
        return []
    plain = _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    data = json.loads(plain)
    return [str(p) for p in data] if isinstance(data, list) else []


def mask_phone_number(phone: str) -> str:
    p = str(phone or "").strip()
    if len(p) >= 7:
        return f"{p[:3]}****{p[-4:]}"
    return "***"
