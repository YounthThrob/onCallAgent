"""M1 Change 2: deliver-raw-feishu-alerts-via-outbox 单元测试"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import Incident, Notification, OutboxEvent, Tenant, TenantIntegration
from app.services.notifiers.feishu import FeishuNotifier, compute_feishu_sign, mask_webhook_url
from app.workers.notification_worker import NotificationWorker
from app.workers.outbox_relay import OutboxRelay


class InMemoryPublisher:
    def __init__(self, fail_times: int = 0):
        self.fail_times = fail_times
        self.published: list[tuple[str, dict]] = []
        self.dlq: list[tuple[str, dict, str]] = []

    async def publish(self, routing_key: str, body: dict, *, message_id=None) -> None:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("RabbitMQ temporarily unavailable")
        self.published.append((routing_key, body))

    async def publish_dlq(self, routing_key: str, body: dict, *, reason: str, message_id=None) -> None:
        self.dlq.append((routing_key, body, reason))


@pytest_asyncio.fixture
async def notif_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session:
        t = Tenant(id="tenant-a", name="Tenant A", slug="tenant-a")
        inc = Incident(
            id="inc-1",
            tenant_id="tenant-a",
            alertmanager_group_key="gk-1",
            status="OPEN",
            alertname="HighCPU",
            service="order-api",
            severity="critical",
        )
        feishu_cfg = TenantIntegration(
            tenant_id="tenant-a",
            integration_type="feishu",
            integration_key="feishu-tenant-a",
            webhook_secret="feishu-sign-secret",
            auth_mode="hmac-sha256",
            extra_config={"webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/super-secret-hook-id"},
        )
        ev = OutboxEvent(
            id="ev-1",
            tenant_id="tenant-a",
            event_type="incident.firing",
            aggregate_type="incident",
            aggregate_id="inc-1",
            idempotency_key="idem-1",
            payload={
                "tenant_id": "tenant-a",
                "incident_id": "inc-1",
                "alertname": "HighCPU",
                "service": "order-api",
                "environment": "production",
                "severity": "critical",
                "summary": "CPU > 95%",
            },
            status="PENDING",
        )
        session.add_all([t, inc, feishu_cfg, ev])
        await session.commit()

    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_outbox_relay_retries_when_mq_down_then_publishes(notif_db):
    """RabbitMQ 暂不可用时 OutboxEvent 保持 PENDING，恢复后可靠投递并标记 PUBLISHED。"""
    pub = InMemoryPublisher(fail_times=1)
    relay = OutboxRelay(session_factory=notif_db, publisher=pub, batch_size=10)

    p1, f1 = await relay.relay_once()
    assert (p1, f1) == (0, 1)
    async with notif_db() as s:
        ev = (await s.execute(select(OutboxEvent).where(OutboxEvent.id == "ev-1"))).scalar_one()
        assert ev.status == "PENDING"
        assert ev.retry_count == 1

    p2, f2 = await relay.relay_once()
    assert (p2, f2) == (1, 0)
    assert len(pub.published) == 1
    assert pub.published[0][0] == "incident.firing"

    async with notif_db() as s:
        ev = (await s.execute(select(OutboxEvent).where(OutboxEvent.id == "ev-1"))).scalar_one()
        assert ev.status == "PUBLISHED"
        assert ev.published_at is not None


@pytest.mark.asyncio
async def test_notification_worker_sends_feishu_and_is_idempotent(notif_db):
    """飞书原始告警发送不依赖 AI/Milvus，且重复消费同一 event_id 幂等跳过。"""
    pub = InMemoryPublisher()
    relay = OutboxRelay(session_factory=notif_db, publisher=pub)
    await relay.relay_once()
    envelope = pub.published[0][1]

    fake_feishu = FeishuNotifier()
    fake_feishu.send = AsyncMock(return_value=None)

    worker = NotificationWorker(
        session_factory=notif_db,
        publisher=pub,
        feishu_notifier=fake_feishu,
        max_retries=3,
        retry_base_delay=0.0,
    )

    s1 = await worker.handle_event(envelope)
    assert s1 == "SENT"
    assert fake_feishu.send.await_count == 1

    # 重复投递同一事件应幂等跳过，不重复发飞书
    s2 = await worker.handle_event(envelope)
    assert s2 == "DUPLICATE"
    assert fake_feishu.send.await_count == 1


@pytest.mark.asyncio
async def test_notification_worker_routes_to_dlq_with_masked_webhook(notif_db):
    """飞书持续失败超过重试上限后转入 DLQ，且错误日志与数据库不含完整 Webhook URL。"""
    pub = InMemoryPublisher()
    relay = OutboxRelay(session_factory=notif_db, publisher=pub)
    await relay.relay_once()
    envelope = pub.published[0][1]

    secret_url = "https://open.feishu.cn/open-apis/bot/v2/hook/super-secret-hook-id"
    fake_feishu = FeishuNotifier()
    fake_feishu.send = AsyncMock(side_effect=RuntimeError(f"HTTP 500 calling {secret_url}"))

    worker = NotificationWorker(
        session_factory=notif_db,
        publisher=pub,
        feishu_notifier=fake_feishu,
        max_retries=3,
        retry_base_delay=0.0,
    )

    status = await worker.handle_event(envelope)
    assert status == "DLQ"
    assert fake_feishu.send.await_count == 3
    assert len(pub.dlq) == 1

    async with notif_db() as s:
        notif = (await s.execute(select(Notification))).scalar_one()
        assert notif.status == "DLQ"
        assert notif.retry_count == 3
        assert "super-secret-hook-id" not in (notif.last_error or "")
        assert "super-secret-hook-id" not in notif.target_summary


def test_feishu_sign_and_mask_helpers():
    """验证飞书签名计算与 Webhook URL 脱敏函数。"""
    sig = compute_feishu_sign("sec", 1700000000)
    assert isinstance(sig, str) and len(sig) > 20
    masked = mask_webhook_url("https://open.feishu.cn/open-apis/bot/v2/hook/my-secret")
    assert "my-secret" not in masked
    assert masked.startswith("feishu://hook/")
