"""统一认证与 RBAC 权限依赖（HS256 JWT + 服务端强制 tenant_id 上下文）"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Callable, Optional

from fastapi import Depends, Header

from app.config import config
from app.core.exceptions import AppError

VALID_ROLES = ("platform_admin", "tenant_admin", "tenant_viewer")


@dataclass(frozen=True)
class Principal:
    """已认证主体（tenant_id 与 role 严格由服务端 Token 解析，绝不信任请求参）。"""

    user_id: str
    tenant_id: str
    role: str


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def issue_access_token(
    *,
    user_id: str,
    tenant_id: str,
    role: str,
    secret: Optional[str] = None,
    expires_in: Optional[int] = None,
) -> str:
    """签发 HS256 JWT 访问令牌。"""
    if role not in VALID_ROLES:
        raise ValueError(f"不支持的角色: {role}")
    now = int(time.time())
    exp = now + (expires_in if expires_in is not None else config.auth_jwt_expire_seconds)
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url_encode(
        json.dumps(
            {"sub": user_id, "tenant_id": tenant_id, "role": role, "iat": now, "exp": exp},
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    key = (secret or config.auth_jwt_secret).encode("utf-8")
    sig = _b64url_encode(hmac.new(key, signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def decode_access_token(token: str, secret: Optional[str] = None) -> Principal:
    """验证并解析 HS256 JWT 令牌。"""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("JWT 格式非法")
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        key = (secret or config.auth_jwt_secret).encode("utf-8")
        expected_sig = _b64url_encode(hmac.new(key, signing_input, hashlib.sha256).digest())
        if not hmac.compare_digest(expected_sig, sig_b64):
            raise ValueError("JWT 签名无效")

        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            raise ValueError("JWT 已过期")

        user_id = str(payload.get("sub") or "").strip()
        tenant_id = str(payload.get("tenant_id") or "").strip()
        role = str(payload.get("role") or "").strip()
        if not user_id or not tenant_id or role not in VALID_ROLES:
            raise ValueError("JWT 载荷缺少必要身份字段")

        return Principal(user_id=user_id, tenant_id=tenant_id, role=role)
    except Exception as exc:
        raise AppError(
            status_code=401,
            code="UNAUTHORIZED",
            message=f"认证失败: {exc}",
        ) from exc


async def get_current_principal(
    authorization: Optional[str] = Header(default=None),
) -> Principal:
    """FastAPI 依赖：提取并验证 Bearer JWT。"""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError(
            status_code=401,
            code="UNAUTHORIZED",
            message="缺少有效的 Bearer 认证令牌",
        )
    token = authorization[7:].strip()
    return decode_access_token(token)


def require_role(*allowed_roles: str) -> Callable:
    """FastAPI 依赖工厂：强制校验主体角色属于允许集合。"""

    async def _checker(principal: Principal = Depends(get_current_principal)) -> Principal:
        if principal.role not in allowed_roles:
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message=f"当前角色 '{principal.role}' 无权执行此操作",
            )
        return principal

    return _checker
