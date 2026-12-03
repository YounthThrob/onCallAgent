"""分级告警通知升级路由与防电话风暴频控（PRD §15.3）

默认规则：
- severity 缺失或未知：仅 feishu（严禁默认外呼电话，避免电话风暴）
- severity == warning：feishu + sms
- severity == critical：feishu + sms + vms
管理员可按租户覆盖规则。
"""

from __future__ import annotations

import hashlib
import time
from typing import Optional

DEFAULT_ESCALATION_POLICY: dict[str, list[str]] = {
    "default": ["feishu"],
    "info": ["feishu"],
    "warning": ["feishu", "sms"],
    "critical": ["feishu", "sms", "vms"],
}


class NotificationRouter:
    """按告警等级解析通知渠道，并对语音外呼施加防风暴冷却窗口。"""

    def __init__(self, vms_cooldown_seconds: float = 900.0):
        self.vms_cooldown_seconds = vms_cooldown_seconds
        self._last_vms_call: dict[str, float] = {}

    def resolve_channels(
        self,
        severity: Optional[str],
        tenant_overrides: Optional[dict[str, list[str]]] = None,
    ) -> list[str]:
        sev = (severity or "").strip().lower()
        policy = dict(DEFAULT_ESCALATION_POLICY)
        if tenant_overrides:
            for k, v in tenant_overrides.items():
                policy[k.strip().lower()] = list(v)

        if not sev or sev not in policy:
            return list(policy.get("default", ["feishu"]))
        return list(policy[sev])

    def allow_vms_call(self, tenant_id: str, incident_id: str, phone_number: str) -> bool:
        """同一 (租户, 事件, 被叫人) 在冷却窗口内仅允许一次语音外呼，防止电话风暴。"""
        phone_hash = hashlib.sha256(phone_number.encode("utf-8")).hexdigest()[:16]
        key = f"{tenant_id}:{incident_id}:{phone_hash}"
        now = time.monotonic()
        last = self._last_vms_call.get(key)
        if last is not None and (now - last) < self.vms_cooldown_seconds:
            return False
        self._last_vms_call[key] = now
        return True


notification_router = NotificationRouter()
