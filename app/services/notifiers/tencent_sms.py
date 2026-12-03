"""腾讯云短信 SMS 通知发送器（含渠道开通与模板审核就绪检查）"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional


def check_sms_channel_ready(cfg: dict[str, Any] | None) -> tuple[bool, str]:
    """显式检查腾讯云短信 SMS 是否已开通且模板已审核通过。"""
    if not cfg or not cfg.get("enabled"):
        return False, "腾讯云短信 SMS 渠道未开通或未启用"
    if not cfg.get("template_approved"):
        return False, "腾讯云短信 SMS 通知模板尚未审核通过"
    if not cfg.get("sdk_app_id") or not cfg.get("template_id") or not cfg.get("sign_name"):
        return False, "腾讯云短信 SMS 缺少 sdk_app_id / template_id / sign_name 配置"
    return True, "ready"


class TencentSMSNotifier:
    """腾讯云短信通知发送器"""

    def __init__(self, sdk_send_fn: Optional[Callable[[dict[str, Any]], dict[str, Any]]] = None):
        self._sdk_send_fn = sdk_send_fn

    async def send(
        self,
        *,
        channel_cfg: dict[str, Any],
        phone_numbers: list[str],
        template_params: list[str],
    ) -> tuple[str, str]:
        """返回 (status: SENT | SKIPPED_UNAVAILABLE | FAILED, message)。"""
        ready, reason = check_sms_channel_ready(channel_cfg)
        if not ready:
            return "SKIPPED_UNAVAILABLE", reason
        if not phone_numbers:
            return "SKIPPED_UNAVAILABLE", "联系人组无有效手机号"

        req = {
            "SmsSdkAppId": channel_cfg["sdk_app_id"],
            "SignName": channel_cfg["sign_name"],
            "TemplateId": channel_cfg["template_id"],
            "PhoneNumberSet": phone_numbers,
            "TemplateParamSet": template_params,
        }
        if self._sdk_send_fn is None:
            return "SKIPPED_UNAVAILABLE", "未配置腾讯云 SMS SDK 客户端凭据"

        try:
            await asyncio.to_thread(self._sdk_send_fn, req)
            return "SENT", "OK"
        except Exception as exc:
            return "FAILED", f"SMS 发送失败: {type(exc).__name__}"
