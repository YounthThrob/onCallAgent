"""飞书自定义机器人通知发送器（支持签名、超时与 Webhook URL 脱敏）"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from typing import Any, Optional

import httpx

from app.config import config


def mask_webhook_url(url: str) -> str:
    """脱敏飞书 Webhook URL，避免完整 Hook Token 落入日志或数据库。"""
    if not url:
        return "feishu://unconfigured"
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:10]
    return f"feishu://hook/{digest}"


def compute_feishu_sign(secret: str, timestamp: int) -> str:
    """按飞书自定义机器人官方文档计算签名：Base64(HMAC-SHA256(f'{timestamp}\\n{secret}', ''))。"""
    string_to_sign = f"{timestamp}\n{secret}".encode("utf-8")
    hmac_code = hmac.new(string_to_sign, digestmod=hashlib.sha256).digest()
    return base64.b64encode(hmac_code).decode("utf-8")


def build_feishu_alert_card(
    event_type: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """构建飞书交互卡片消息体（区分 firing 原始告警与 resolved 恢复通知）。"""
    is_resolved = event_type == "incident.resolved"
    title_prefix = "✅ [已恢复]" if is_resolved else "🚨 [告警触发]"
    template_color = "green" if is_resolved else "red"

    alertname = payload.get("alertname") or "未知告警"
    service = payload.get("service") or "未识别服务"
    env = payload.get("environment") or "未标注环境"
    severity = payload.get("severity") or "未分级"
    summary = payload.get("summary") or "无附加摘要"
    incident_id = payload.get("incident_id") or ""

    content_md = (
        f"**事件 ID**: `{incident_id}`\n"
        f"**目标服务**: `{service}` ({env})\n"
        f"**告警级别**: `{severity}`\n"
        f"**摘要说明**: {summary}"
    )

    return {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": f"{title_prefix} {alertname}"},
                "template": template_color,
            },
            "elements": [
                {"tag": "markdown", "content": content_md},
            ],
        },
    }


class FeishuNotifier:
    """飞书自定义机器人异步发送器"""

    def __init__(self, timeout: Optional[float] = None):
        self.timeout = timeout or config.feishu_request_timeout

    async def send(
        self,
        *,
        webhook_url: str,
        event_type: str,
        payload: dict[str, Any],
        sign_secret: Optional[str] = None,
    ) -> None:
        body = build_feishu_alert_card(event_type, payload)
        if sign_secret:
            ts = int(time.time())
            body["timestamp"] = str(ts)
            body["sign"] = compute_feishu_sign(sign_secret, ts)

        masked_target = mask_webhook_url(webhook_url)
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(webhook_url, json=body)
                if resp.status_code >= 400:
                    raise RuntimeError(f"Feishu HTTP {resp.status_code} ({masked_target})")
                data = resp.json()
                # 飞书自定义机器人业务成功码为 code==0 或 StatusCode==0
                code = data.get("code", data.get("StatusCode", 0))
                if code != 0:
                    raise RuntimeError(
                        f"Feishu API error code={code}: {data.get('msg', 'unknown')} ({masked_target})"
                    )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Feishu network error ({masked_target}): {type(exc).__name__}") from exc
