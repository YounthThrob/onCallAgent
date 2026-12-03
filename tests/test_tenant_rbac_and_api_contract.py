"""M1 Change 3: enforce-tenant-rbac-and-api-contract 单元测试"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v2.incidents import router as incidents_router
from app.core.auth import issue_access_token
from app.core.exceptions import REQUEST_ID_HEADER, register_exception_handlers
from app.db.base import Base
from app.db.models import AuditLog, Incident, Tenant
from app.db.session import get_db_session


@pytest_asyncio.fixture
async def rbac_app_and_db():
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
                    id="inc-a-1",
                    tenant_id="tenant-a",
                    alertmanager_group_key="gk-a",
                    status="OPEN",
                    alertname="HighCPU",
                    service="svc-a",
                ),
                Incident(
                    id="inc-b-1",
                    tenant_id="tenant-b",
                    alertmanager_group_key="gk-b",
                    status="OPEN",
                    alertname="DiskFull",
                    service="svc-b",
                ),
            ]
        )
        await session.commit()

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(incidents_router, prefix="/api/v2")

    async def _override_session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_db_session] = _override_session
    yield app, factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_unauthenticated_request_returns_401_with_standard_contract(rbac_app_and_db):
    """未认证请求返回 401 且响应体符合标准错误契约并带匹配 X-Request-ID。"""
    app, _ = rbac_app_and_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v2/incidents")
        assert resp.status_code == 401
        rid = resp.headers.get(REQUEST_ID_HEADER)
        assert rid
        body = resp.json()
        assert body["code"] == "UNAUTHORIZED"
        assert body["request_id"] == rid
        assert "message" in body


@pytest.mark.asyncio
async def test_cross_tenant_read_blocked_and_audited(rbac_app_and_db):
    """租户 A 列表仅见本租户数据；越权读取租户 B 资源返回 403 并写入 AuditLog。"""
    app, factory = rbac_app_and_db
    token_a = issue_access_token(user_id="user-a", tenant_id="tenant-a", role="tenant_viewer")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 列表仅返回 tenant-a 的 Incident
        r_list = await client.get(
            "/api/v2/incidents",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert r_list.status_code == 200
        items = r_list.json()["items"]
        assert len(items) == 1
        assert items[0]["id"] == "inc-a-1"

        # 越权读取 tenant-b 的 inc-b-1
        r_cross = await client.get(
            "/api/v2/incidents/inc-b-1",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert r_cross.status_code == 403
        assert r_cross.json()["code"] == "CROSS_TENANT_FORBIDDEN"

    async with factory() as session:
        logs = list((await session.execute(select(AuditLog))).scalars().all())
        assert len(logs) == 1
        assert logs[0].tenant_id == "tenant-a"
        assert logs[0].actor_id == "user-a"
        assert logs[0].resource_id == "inc-b-1"
        assert logs[0].outcome == "DENIED"


@pytest.mark.asyncio
async def test_rbac_blocks_viewer_mutation_and_allows_admin_with_audit(rbac_app_and_db):
    """tenant_viewer 执行写操作返回 403；tenant_admin 可关闭本租户 Incident 并留审计。"""
    app, factory = rbac_app_and_db
    viewer_token = issue_access_token(user_id="viewer-a", tenant_id="tenant-a", role="tenant_viewer")
    admin_token = issue_access_token(user_id="admin-a", tenant_id="tenant-a", role="tenant_admin")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_denied = await client.post(
            "/api/v2/incidents/inc-a-1/close",
            headers={"Authorization": f"Bearer {viewer_token}"},
        )
        assert r_denied.status_code == 403
        assert r_denied.json()["code"] == "FORBIDDEN"

        r_ok = await client.post(
            "/api/v2/incidents/inc-a-1/close",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "CLOSED"

        r_not_found = await client.get(
            "/api/v2/incidents/non-existent",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_not_found.status_code == 404
        assert r_not_found.json()["code"] == "INCIDENT_NOT_FOUND"
        assert r_not_found.json()["request_id"] == r_not_found.headers[REQUEST_ID_HEADER]

    async with factory() as session:
        inc = (await session.execute(select(Incident).where(Incident.id == "inc-a-1"))).scalar_one()
        assert inc.status == "CLOSED"
        logs = list((await session.execute(select(AuditLog))).scalars().all())
        assert any(l.action == "incident.close" and l.outcome == "ALLOWED" for l in logs)
