"""M2 Change 1: manage-service-registry-lite 单元测试"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v2.service_mappings import router as service_mappings_router
from app.core.auth import issue_access_token
from app.core.exceptions import register_exception_handlers
from app.db.base import Base
from app.db.models import AuditLog, Tenant
from app.db.session import get_db_session
from app.services.service_registry import service_registry_service


@pytest_asyncio.fixture
async def registry_app_and_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session:
        session.add_all(
            [
                Tenant(id="tenant-a", name="Tenant A", slug="tenant-a"),
                Tenant(id="tenant-b", name="Tenant B", slug="tenant-b"),
            ]
        )
        await session.commit()

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(service_mappings_router, prefix="/api/v2")

    async def _override_session():
        async with factory() as s:
            yield s

    app.dependency_overrides[get_db_session] = _override_session
    yield app, factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_service_mapping_crud_audit_and_conflict(registry_app_and_db):
    """租户管理员可新增/更新/禁用服务映射并留审计；重复创建返回 409；非法选择器返回 422。"""
    app, factory = registry_app_and_db
    admin_a = issue_access_token(user_id="adm-a", tenant_id="tenant-a", role="tenant_admin")
    viewer_a = issue_access_token(user_id="vw-a", tenant_id="tenant-a", role="tenant_viewer")

    payload = {
        "service_name": "order-api",
        "environment": "production",
        "prometheus_label_selectors": {"job": "order-api", "env": "prod"},
        "cls_region": "ap-beijing",
        "cls_logset_id": "logset-001",
        "cls_topic_id": "topic-order-001",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # viewer 不可写
        r_forbid = await client.post(
            "/api/v2/service-mappings",
            json=payload,
            headers={"Authorization": f"Bearer {viewer_a}"},
        )
        assert r_forbid.status_code == 403

        # admin 创建成功
        r_create = await client.post(
            "/api/v2/service-mappings",
            json=payload,
            headers={"Authorization": f"Bearer {admin_a}"},
        )
        assert r_create.status_code == 201
        created_id = r_create.json()["id"]

        # 重复创建冲突 409
        r_dup = await client.post(
            "/api/v2/service-mappings",
            json=payload,
            headers={"Authorization": f"Bearer {admin_a}"},
        )
        assert r_dup.status_code == 409
        assert r_dup.json()["code"] == "SERVICE_MAPPING_CONFLICT"

        # 非法 PromQL 选择器值被拦截 422
        bad = dict(payload, service_name="bad-svc", prometheus_label_selectors={"job": 'evil"} or up{'})
        r_bad = await client.post(
            "/api/v2/service-mappings",
            json=bad,
            headers={"Authorization": f"Bearer {admin_a}"},
        )
        assert r_bad.status_code == 422

        # 软禁用映射
        r_del = await client.delete(
            f"/api/v2/service-mappings/{created_id}",
            headers={"Authorization": f"Bearer {admin_a}"},
        )
        assert r_del.status_code == 200
        assert r_del.json()["enabled"] is False

    async with factory() as session:
        logs = list((await session.execute(select(AuditLog))).scalars().all())
        assert any(l.action == "service_mapping.create" for l in logs)
        assert any(l.action == "service_mapping.update" for l in logs)


@pytest.mark.asyncio
async def test_resolver_is_strict_and_never_guesses_cross_topic_or_tenant(registry_app_and_db):
    """确定性解析必须严格匹配 (tenant_id, service_name, environment)，缺失时绝不模糊猜测。"""
    app, factory = registry_app_and_db
    admin_a = issue_access_token(user_id="adm-a", tenant_id="tenant-a", role="tenant_admin")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post(
            "/api/v2/service-mappings",
            json={
                "service_name": "order-api",
                "environment": "production",
                "prometheus_label_selectors": {"service": "order-api"},
                "cls_region": "ap-beijing",
                "cls_logset_id": "ls-a",
                "cls_topic_id": "topic-a",
            },
            headers={"Authorization": f"Bearer {admin_a}"},
        )
        assert r.status_code == 201

    async with factory() as session:
        # 精确命中
        hit = await service_registry_service.resolve(
            session, tenant_id="tenant-a", service_name="order-api", environment="production"
        )
        assert hit.mapped is True
        assert hit.mapping is not None and hit.mapping.cls_topic_id == "topic-a"

        # 相似服务名绝不模糊命中
        miss_svc = await service_registry_service.resolve(
            session, tenant_id="tenant-a", service_name="order", environment="production"
        )
        assert miss_svc.mapped is False
        assert miss_svc.mapping is None
        assert "缺少服务与日志主题映射" in miss_svc.reason

        # 跨租户绝不命中
        miss_tenant = await service_registry_service.resolve(
            session, tenant_id="tenant-b", service_name="order-api", environment="production"
        )
        assert miss_tenant.mapped is False
        assert miss_tenant.mapping is None
