"""M4 Change 1: escalate-notifications-with-sms-vms-dlq 单元测试"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v2.contact_groups import router as contact_groups_router
from app.api.v2.notifications import router as notifications_router
from app.core.auth import issue_access_token
from app.core.exceptions import register_exception_handlers
from app.db.base import Base
from app.db.models import AuditLog, ContactGroup, Incident, Notification, OutboxEvent, Tenant
from app.db.session import get_db_session
from app.services.notification_router import NotificationRouter
from app.services.notifiers.tencent_sms import TencentSMSNotifier
from app.services.notifiers.tencent_vms import TencentVMSNotifier


@pytest_asyncio.fixture
async def escalation_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session:
        session.add_all(
            [
                Tenant(id="tenant-a", name="Tenant A", slug="tenant-a"),
                Tenant(id="tenant-b", name="Tenant B", slug="tenant-b"),
                Incident(
                    id="inc-a",
                    tenant_id="tenant-a",
                    alertmanager_group_key="gk-a",
                    status="OPEN",
                    alertname="HighCPU",
                    service="order-api",
                ),
                Notification(
                    id="notif-dlq-a",
                    tenant_id="tenant-a",
                    incident_id="inc-a",
                    event_id="ev-1",
                    notification_type="RAW_ALERT",
                    channel="feishu",
                    status="DLQ",
                    retry_count=3,
                    target_summary="feishu://hook/abc",
                    last_error="HTTP 500",
                ),
            ]
        )
        await session.commit()

    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_contact_group_encrypts_at_rest_and_masks_in_api(escalation_db):
    """联系人组手机号必须加密存储且 API 返回脱敏格式并记录审计。"""
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(contact_groups_router, prefix="/api/v2")

    async def _override():
        async with escalation_db() as s:
            yield s

    app.dependency_overrides[get_db_session] = _override
    admin_a = issue_access_token(user_id="adm-a", tenant_id="tenant-a", role="tenant_admin")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post(
            "/api/v2/contact-groups",
            json={"name": "核心值班组", "phone_numbers": ["13812345678", "13987654321"]},
            headers={"Authorization": f"Bearer {admin_a}"},
        )
        assert r.status_code == 201
        body = r.json()
        assert body["masked_phone_numbers"] == ["138****5678", "139****4321"]
        assert "13812345678" not in str(body)

    async with escalation_db() as session:
        cg = (await session.execute(select(ContactGroup))).scalar_one()
        assert "13812345678" not in cg.phone_numbers_encrypted
        assert "13987654321" not in cg.phone_numbers_encrypted
        logs = list((await session.execute(select(AuditLog))).scalars().all())
        assert any(l.action == "contact_group.create" for l in logs)


def test_notification_router_defaults_safe_and_prevents_call_storm():
    """缺失/未知 severity 仅飞书不拨打电话；warning 飞书+短信；critical 飞书+短信+电话且防风暴。"""
    router = NotificationRouter(vms_cooldown_seconds=900)
    assert router.resolve_channels(None) == ["feishu"]
    assert router.resolve_channels("") == ["feishu"]
    assert router.resolve_channels("unknown-sev") == ["feishu"]
    assert router.resolve_channels("warning") == ["feishu", "sms"]
    assert router.resolve_channels("critical") == ["feishu", "sms", "vms"]

    # 同一事件同一被叫人在冷却期内只允许拨打一次
    assert router.allow_vms_call("tenant-a", "inc-1", "13812345678") is True
    assert router.allow_vms_call("tenant-a", "inc-1", "13812345678") is False


@pytest.mark.asyncio
async def test_sms_and_vms_report_explicit_unavailable_when_template_unapproved():
    """SMS/VMS 模板未审核或渠道未开通时必须返回 SKIPPED_UNAVAILABLE 与明确原因。"""
    sms = TencentSMSNotifier()
    st_sms, msg_sms = await sms.send(
        channel_cfg={"enabled": True, "template_approved": False},
        phone_numbers=["13812345678"],
        template_params=["HighCPU"],
    )
    assert st_sms == "SKIPPED_UNAVAILABLE"
    assert "审核" in msg_sms

    vms = TencentVMSNotifier()
    st_vms, msg_vms = await vms.send(
        channel_cfg={"enabled": False, "template_approved": False},
        phone_number="13812345678",
        template_params=["HighCPU"],
    )
    assert st_vms == "SKIPPED_UNAVAILABLE"
    assert "未开通" in msg_vms


@pytest.mark.asyncio
async def test_dlq_notification_manual_replay_and_cross_tenant_block(escalation_db):
    """租户管理员可人工重放本租户 DLQ 通知并写 Outbox 与审计；跨租户重放被拒绝。"""
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(notifications_router, prefix="/api/v2")

    async def _override():
        async with escalation_db() as s:
            yield s

    app.dependency_overrides[get_db_session] = _override
    admin_a = issue_access_token(user_id="adm-a", tenant_id="tenant-a", role="tenant_admin")
    admin_b = issue_access_token(user_id="adm-b", tenant_id="tenant-b", role="tenant_admin")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_cross = await client.post(
            "/api/v2/notifications/notif-dlq-a/replay",
            headers={"Authorization": f"Bearer {admin_b}"},
        )
        assert r_cross.status_code == 403

        r_ok = await client.post(
            "/api/v2/notifications/notif-dlq-a/replay",
            headers={"Authorization": f"Bearer {admin_a}"},
        )
        assert r_ok.status_code == 202
        assert r_ok.json()["status"] == "PENDING"

    async with escalation_db() as session:
        outbox = (await session.execute(select(OutboxEvent))).scalar_one()
        assert outbox.event_type == "notification.replay.feishu"
