"""Notification Worker：消费告警/恢复事件并可靠发送飞书通知（零 LLM/Milvus 依赖）

职责：
1. 按 (tenant_id, event_id, channel) 幂等去重，防止重复发送
2. 读取租户独立飞书 Webhook 配置并执行指数退避重试
3. 超过重试上限时将事件路由至通知死信队列（DLQ）并在 notifications 表记录脱敏失败原因
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Optional

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import config
from app.core.mq import EventPublisher, RabbitMQBroker
from app.db.models import Notification, TenantIntegration
from app.db.session import get_session_factory
from app.services.notifiers.feishu import FeishuNotifier, mask_webhook_url


class NotificationWorker:
    """异步原始告警与恢复通知消费者"""

    def __init__(
        self,
        session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
        publisher: Optional[EventPublisher] = None,
        feishu_notifier: Optional[FeishuNotifier] = None,
        max_retries: Optional[int] = None,
        retry_base_delay: Optional[float] = None,
    ):
        self.session_factory = session_factory or get_session_factory()
        self.publisher: EventPublisher = publisher or RabbitMQBroker()
        self.feishu_notifier = feishu_notifier or FeishuNotifier()
        self.max_retries = max_retries if max_retries is not None else config.notification_max_retries
        self.retry_base_delay = (
            retry_base_delay if retry_base_delay is not None else config.notification_retry_base_delay
        )

    async def handle_event(self, event: dict[str, Any]) -> str:
        """处理单条通知事件，返回最终 Notification 状态（SENT / DLQ / DUPLICATE / SKIPPED_UNAVAILABLE）。"""
        event_id = str(event["event_id"])
        event_type = str(event["event_type"])
        tenant_id = str(event["tenant_id"])
        payload = dict(event.get("payload") or {})
        incident_id = str(payload.get("incident_id") or event.get("aggregate_id") or "")
        notif_type = "RESOLVED" if event_type == "incident.resolved" else "RAW_ALERT"

        async with self.session_factory() as session:
            # 1. 消费幂等检查
            dup_stmt = select(Notification).where(
                Notification.tenant_id == tenant_id,
                Notification.event_id == event_id,
                Notification.channel == "feishu",
            )
            existing = (await session.execute(dup_stmt)).scalar_one_or_none()
            if existing is not None and existing.status == "SENT":
                logger.info(f"通知已幂等跳过: tenant={tenant_id}, event={event_id}, channel=feishu")
                return "DUPLICATE"

            # 2. 查找租户独立飞书配置
            cfg_stmt = select(TenantIntegration).where(
                TenantIntegration.tenant_id == tenant_id,
                TenantIntegration.integration_type == "feishu",
                TenantIntegration.enabled.is_(True),
            )
            feishu_cfg = (await session.execute(cfg_stmt)).scalar_one_or_none()

            if existing is None:
                notification = Notification(
                    tenant_id=tenant_id,
                    incident_id=incident_id,
                    event_id=event_id,
                    notification_type=notif_type,
                    channel="feishu",
                    status="PENDING",
                    target_summary="",
                )
                session.add(notification)
                await session.flush()
            else:
                notification = existing

            if feishu_cfg is None or not feishu_cfg.extra_config.get("webhook_url"):
                notification.status = "SKIPPED_UNAVAILABLE"
                notification.last_error = "租户未配置或未启用飞书机器人 Webhook"
                await session.commit()
                return "SKIPPED_UNAVAILABLE"

            webhook_url = str(feishu_cfg.extra_config["webhook_url"])
            sign_secret = feishu_cfg.webhook_secret or None
            notification.target_summary = mask_webhook_url(webhook_url)

            # 3. 指数退避重试发送
            last_error = ""
            for attempt in range(1, self.max_retries + 1):
                try:
                    await self.feishu_notifier.send(
                        webhook_url=webhook_url,
                        event_type=event_type,
                        payload=payload,
                        sign_secret=sign_secret,
                    )
                    notification.status = "SENT"
                    notification.retry_count = attempt - 1
                    notification.last_error = None
                    notification.sent_at = datetime.now(timezone.utc)
                    await session.commit()
                    return "SENT"
                except Exception as exc:
                    # 确保错误摘要不包含完整 Webhook URL
                    safe_err = str(exc).replace(webhook_url, notification.target_summary)
                    last_error = safe_err[:500]
                    notification.retry_count = attempt
                    notification.last_error = last_error
                    logger.warning(
                        f"飞书通知失败 (tenant={tenant_id}, attempt={attempt}/{self.max_retries}): {last_error}"
                    )
                    if attempt < self.max_retries and self.retry_base_delay > 0:
                        await asyncio.sleep(self.retry_base_delay * (2 ** (attempt - 1)))

            # 4. 超过重试上限 -> 落库 FAILED/DLQ 并转发至死信队列
            notification.status = "DLQ"
            notification.last_error = last_error
            await session.commit()

        await self.publisher.publish_dlq(
            routing_key=f"feishu.{event_type}",
            body=event,
            reason=last_error,
            message_id=event_id,
        )
        return "DLQ"
