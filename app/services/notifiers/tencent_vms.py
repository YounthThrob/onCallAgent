"""腾讯云语音消息 VMS 通知发送器（含渠道开通与语音模板审核就绪检查）"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional


def check_vms_channel_ready(cfg: dict[str, Any] | None) -> tuple[bool, str]:
    """显式检查腾讯云语音消息 VMS 是否已开通且语音通知模板已审核通过。"""
    if not cfg or not cfg.get("enabled"):
        return False, "腾讯云语音消息 VMS 渠道未开通或未启用"
    if not cfg.get("template_approved"):
        return False, "腾讯云语音消息 VMS 语音模板尚未审核通过"
    if not cfg.get("voice_sdk_app_id") or not cfg.get("template_id"):
        return False, "腾讯云语音消息 VMS 缺少 voice_sdk_app_id / template_id 配置"
    return True, "ready"


class TencentVMSNotifier:
    """腾讯云语音电话通知发送器"""

    def __init__(self, sdk_call_fn: Optional[Callable[[dict[str, Any]], dict[str, Any]]] = None):
        self._sdk_call_fn = sdk_call_fn

    async def send(
        self,
        *,
        channel_cfg: dict[str, Any],
        phone_number: str,
        template_params: list[str],
    ) -> tuple[str, str]:
        """返回 (status: SENT | SKIPPED_UNAVAILABLE | FAILED, message)。"""
        ready, reason = check_vms_channel_ready(channel_cfg)
        if not ready:
            return "SKIPPED_UNAVAILABLE", reason
        if not phone_number:
            return "SKIPPED_UNAVAILABLE", "无有效被叫手机号"

        req = {
            "VoiceSdkAppid": channel_cfg["voice_sdk_app_id"],
            "TemplateId": channel_cfg["template_id"],
            "CalledNumber": phone_number,
            "TemplateParamSet": template_params,
        }
        if self._sdk_call_fn is None:
            return "SKIPPED_UNAVAILABLE", "未配置腾讯云 VMS SDK 客户端凭据"

        try:
            await asyncio.to_thread(self._sdk_call_fn, req)
            return "SENT", "OK"
        except Exception as exc:
            return "FAILED", f"VMS 语音外呼失败: {type(exc).__name__}"
