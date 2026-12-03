"""Outbox Relay 后台进程（零 LLM/Milvus/MCP 依赖）

使用行级锁（FOR UPDATE SKIP LOCKED）批量拉取 PENDING 状态 OutboxEvent，
经 RabbitMQ Publisher Confirms 确认后再标记为 PUBLISHED。
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import config
from app.core.mq import EventPublisher, RabbitMQBroker
from app.db.models import OutboxEvent
from app.db.session import get_session_factory


class OutboxRelay:
    """PostgreSQL Outbox -> RabbitMQ 可靠事件中继器"""

    def __init__(
        self,
        session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
        publisher: Optional[EventPublisher] = None,
        batch_size: Optional[int] = None,
        poll_interval: Optional[float] = None,
    ):
        self.session_factory = session_factory or get_session_factory()
        self.publisher: EventPublisher = publisher or RabbitMQBroker()
        self.batch_size = batch_size or config.outbox_batch_size
        self.poll_interval = poll_interval or config.outbox_poll_interval_seconds
        self._stopped = False

    async def relay_once(self) -> tuple[int, int]:
        """执行单轮 Outbox 扫描与投递，返回 (成功数, 失败数)。"""
        published = 0
        failed = 0

        async with self.session_factory() as session:
            stmt = (
                select(OutboxEvent)
                .where(OutboxEvent.status == "PENDING")
                .order_by(OutboxEvent.created_at.asc())
                .limit(self.batch_size)
                .with_for_update(skip_locked=True)
            )
            events = list((await session.execute(stmt)).scalars().all())
            if not events:
                return 0, 0

            for ev in events:
                envelope = {
                    "event_id": ev.id,
                    "event_type": ev.event_type,
                    "tenant_id": ev.tenant_id,
                    "aggregate_type": ev.aggregate_type,
                    "aggregate_id": ev.aggregate_id,
                    "payload": ev.payload,
                }
                try:
                    await self.publisher.publish(
                        routing_key=ev.event_type,
                        body=envelope,
                        message_id=ev.id,
                    )
                    ev.status = "PUBLISHED"
                    ev.published_at = datetime.now(timezone.utc)
                    ev.last_error = None
                    published += 1
                except Exception as exc:
                    ev.retry_count += 1
                    ev.last_error = str(exc)[:500]
                    failed += 1
                    logger.warning(
                        f"OutboxEvent {ev.id} ({ev.event_type}) 投递失败（保持 PENDING 待重试）: {exc}"
                    )

            await session.commit()

        return published, failed

    async def run_forever(self) -> None:
        """持续轮询运行直到收到停止信号。"""
        logger.info("OutboxRelay 启动运行...")
        while not self._stopped:
            try:
                pub, fail = await self.relay_once()
                if pub == 0 and fail == 0:
                    await asyncio.sleep(self.poll_interval)
            except Exception as exc:
                logger.error(f"OutboxRelay 轮询异常: {exc}")
                await asyncio.sleep(max(self.poll_interval, 1.0))

    def stop(self) -> None:
        self._stopped = True
