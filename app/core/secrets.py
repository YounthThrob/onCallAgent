"""租户数据源只读凭证解析器（支持环境变量 / Secret Manager 引用，严禁明文打印）"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class PrometheusCredentials:
    base_url: str
    bearer_token: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@dataclass(frozen=True)
class TencentCLSCredentials:
    secret_id: str
    secret_key: str
    region: str


class SecretResolver:
    """按 secret_ref 或租户配置解析密钥。

    支持格式：
    - `env:VAR_NAME` -> 从环境变量读取
    - 普通字面值（仅限开发测试或已由外部 Vault 注入的值）
    """

    def resolve(self, ref_or_value: Optional[str]) -> str:
        if not ref_or_value:
            return ""
        raw = str(ref_or_value).strip()
        if raw.startswith("env:"):
            env_name = raw[4:].strip()
            return os.getenv(env_name, "")
        return raw


secret_resolver = SecretResolver()
