"""M1 Change 1: ingest-alertmanager-webhooks-idempotently 集成/单元测试"""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v2.integrations import router as v2_integrations_router
from app.db.base import Base
from app.db.models import Alert, Incident, OutboxEvent, Tenant, TenantIntegration
from app.db.session import get_db_session


@pytest_asyncio.fixture
async def db_setup():
    """构建内存异步 SQLite 测试库并预置两个隔离租户。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    async with factory() as session:
        t_a = Tenant(id="tenant-a", name="Tenant A", slug="tenant-a")
        t_b = Tenant(id="tenant-b", name="Tenant B", slug="tenant-b")
        session.add_all([t_a, t_b])
        await session.flush()

        int_a = TenantIntegration(
            tenant_id="tenant-a",
            integration_type="alertmanager",
            integration_key="key-tenant-a",
            webhook_secret="secret-a",
            auth_mode="bearer",
        )
        int_b = TenantIntegration(
            tenant_id="tenant-b",
            integration_type="alertmanager",
            integration_key="key-tenant-b",
            webhook_secret="secret-b",
            auth_mode="hmac-sha256",
        )
        session.add_all([int_a, int_b])
        await session.commit()

    yield factory

    await engine.dispose()


def _make_gateway_app(session_factory):
    """独立构造仅挂载 Alert Gateway 的 FastAPI 应用（零 AI/Milvus 依赖）。"""
    gateway_app = FastAPI()
    gateway_app.include_router(v2_integrations_router, prefix="/api/v2")

    async def _override_session():
        async with session_factory() as s:
            yield s

    gateway_app.dependency_overrides[get_db_session] = _override_session
    return gateway_app


def _sample_payload(
    *,
    group_key: str = '{}:{alertname="HighCPU"}',
    status: str = "firing",
    alerts: list[dict] | None = None,
    extra_tenant_spoof: str | None = None,
) -> dict:
    body = {
        "version": "4",
        "groupKey": group_key,
        "status": status,
        "groupLabels": {"alertname": "HighCPU"},
        "commonLabels": {"alertname": "HighCPU", "severity": "critical"},
        "commonAnnotations": {"summary": "CPU usage > 90%"},
        "alerts": alerts
        or [
            {
                "status": status,
                "labels": {
                    "alertname": "HighCPU",
                    "app": "order-api",
                    "environment": "production",
                    "instance": "10.0.0.1:9100",
                    "severity": "critical",
                },
                "annotations": {"summary": "CPU usage > 90%"},
                "startsAt": "2026-12-03T02:00:00Z",
                "endsAt": "0001-01-01T00:00:00Z",
                "fingerprint": "fp-cpu-1",
            }
        ],
    }
    if extra_tenant_spoof:
        body["tenant_id"] = extra_tenant_spoof
    return body


@pytest.mark.asyncio
async def test_invalid_integration_key_and_auth_rejected(db_setup):
    """无效 integration_key 返回 404，错误 Token 返回 401，且不落库。"""
    app = _make_gateway_app(db_setup)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r404 = await client.post(
            "/api/v2/integrations/alertmanager/unknown-key",
            json=_sample_payload(),
            headers={"Authorization": "Bearer secret-a"},
        )
        assert r404.status_code == 404

        r401 = await client.post(
            "/api/v2/integrations/alertmanager/key-tenant-a",
            json=_sample_payload(),
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert r401.status_code == 401

    async with db_setup() as session:
        assert (await session.scalar(select(func.count(Incident.id)))) == 0
        assert (await session.scalar(select(func.count(OutboxEvent.id)))) == 0


@pytest.mark.asyncio
async def test_duplicate_firing_is_idempotent_and_ignores_spoofed_tenant(db_setup):
    """重复 firing 投递幂等去重，且忽略请求体中伪造的 tenant_id。"""
    app = _make_gateway_app(db_setup)
    payload = _sample_payload(extra_tenant_spoof="tenant-b")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r1 = await client.post(
            "/api/v2/integrations/alertmanager/key-tenant-a",
            json=payload,
            headers={"Authorization": "Bearer secret-a"},
        )
        assert r1.status_code == 202
        d1 = r1.json()
        assert d1["tenant_id"] == "tenant-a"
        assert d1["deduplicated"] is False
        assert d1["outbox_events_created"] == 1

        # 重复推送完全相同告警
        r2 = await client.post(
            "/api/v2/integrations/alertmanager/key-tenant-a",
            json=payload,
            headers={"Authorization": "Bearer secret-a"},
        )
        assert r2.status_code == 202
        d2 = r2.json()
        assert d2["incident_id"] == d1["incident_id"]
        assert d2["deduplicated"] is True
        assert d2["outbox_events_created"] == 0

    async with db_setup() as session:
        assert (await session.scalar(select(func.count(Incident.id)))) == 1
        assert (await session.scalar(select(func.count(Alert.id)))) == 1
        assert (await session.scalar(select(func.count(OutboxEvent.id)))) == 1
        inc = (await session.execute(select(Incident))).scalar_one()
        assert inc.service == "order-api"  # 兼容 app -> service 映射


@pytest.mark.asyncio
async def test_partial_resolved_keeps_incident_open_and_full_resolved_closes(db_setup):
    """同组两条告警仅 1 条 resolved 时不关闭 Incident；全部 resolved 后关闭并写 Outbox。"""
    app = _make_gateway_app(db_setup)
    two_firing = _sample_payload(
        alerts=[
            {
                "status": "firing",
                "labels": {"alertname": "HighCPU", "service": "svc-1", "instance": "i1"},
                "startsAt": "2026-12-03T02:00:00Z",
                "fingerprint": "fp-1",
            },
            {
                "status": "firing",
                "labels": {"alertname": "HighCPU", "service": "svc-1", "instance": "i2"},
                "startsAt": "2026-12-03T02:00:00Z",
                "fingerprint": "fp-2",
            },
        ]
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_fire = await client.post(
            "/api/v2/integrations/alertmanager/key-tenant-a",
            json=two_firing,
            headers={"Authorization": "Bearer secret-a"},
        )
        assert r_fire.status_code == 202
        assert r_fire.json()["firing_alerts"] == 2

        # 仅 fp-1 resolved
        partial = _sample_payload(
            status="firing",
            alerts=[
                {
                    "status": "resolved",
                    "labels": {"alertname": "HighCPU", "service": "svc-1", "instance": "i1"},
                    "startsAt": "2026-12-03T02:00:00Z",
                    "endsAt": "2026-12-03T02:05:00Z",
                    "fingerprint": "fp-1",
                }
            ],
        )
        r_partial = await client.post(
            "/api/v2/integrations/alertmanager/key-tenant-a",
            json=partial,
            headers={"Authorization": "Bearer secret-a"},
        )
        assert r_partial.status_code == 202
        dp = r_partial.json()
        assert dp["incident_status"] == "OPEN"
        assert dp["firing_alerts"] == 1
        assert dp["resolved_alerts"] == 1

        # fp-2 也 resolved -> Incident 转为 RESOLVED
        full = _sample_payload(
            status="resolved",
            alerts=[
                {
                    "status": "resolved",
                    "labels": {"alertname": "HighCPU", "service": "svc-1", "instance": "i2"},
                    "startsAt": "2026-12-03T02:00:00Z",
                    "endsAt": "2026-12-03T02:10:00Z",
                    "fingerprint": "fp-2",
                }
            ],
        )
        r_full = await client.post(
            "/api/v2/integrations/alertmanager/key-tenant-a",
            json=full,
            headers={"Authorization": "Bearer secret-a"},
        )
        assert r_full.status_code == 202
        df = r_full.json()
        assert df["incident_status"] == "RESOLVED"
        assert df["firing_alerts"] == 0
        assert df["resolved_alerts"] == 2
        assert df["outbox_events_created"] == 1


@pytest.mark.asyncio
async def test_two_tenants_with_same_group_key_are_isolated_and_hmac_works(db_setup):
    """双租户使用相同 groupKey 与 fingerprint 时完全隔离，且支持 HMAC-SHA256 签名鉴权。"""
    app = _make_gateway_app(db_setup)
    payload = _sample_payload()
    raw_bytes = json.dumps(payload).encode("utf-8")
    sig = hmac.new(b"secret-b", raw_bytes, hashlib.sha256).hexdigest()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        ra = await client.post(
            "/api/v2/integrations/alertmanager/key-tenant-a",
            json=payload,
            headers={"Authorization": "Bearer secret-a"},
        )
        rb = await client.post(
            "/api/v2/integrations/alertmanager/key-tenant-b",
            content=raw_bytes,
            headers={"Content-Type": "application/json", "X-Webhook-Signature": f"sha256={sig}"},
        )
        assert ra.status_code == 202
        assert rb.status_code == 202
        assert ra.json()["tenant_id"] == "tenant-a"
        assert rb.json()["tenant_id"] == "tenant-b"
        assert ra.json()["incident_id"] != rb.json()["incident_id"]


@pytest.mark.asyncio
async def test_db_commit_failure_rolls_back_and_returns_503(db_setup):
    """数据库事务提交失败时必须回滚且返回非 2xx（503）。"""
    app = _make_gateway_app(db_setup)
    with patch.object(AsyncSession, "commit", AsyncMock(side_effect=RuntimeError("db down"))):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/v2/integrations/alertmanager/key-tenant-a",
                json=_sample_payload(),
                headers={"Authorization": "Bearer secret-a"},
            )
            assert resp.status_code == 503

    async with db_setup() as session:
        assert (await session.scalar(select(func.count(Incident.id)))) == 0
        assert (await session.scalar(select(func.count(OutboxEvent.id)))) == 0
