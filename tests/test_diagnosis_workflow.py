"""M2 Change 3: orchestrate-deterministic-diagnosis-workflow 单元测试"""

from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v2.diagnosis_runs import router as diagnosis_runs_router
from app.core.auth import issue_access_token
from app.core.exceptions import register_exception_handlers
from app.db.base import Base
from app.db.models import Alert, DiagnosisRun, DiagnosisStep, Evidence, Incident, Tenant
from app.db.session import get_db_session
from app.services.auto_diagnosis_policy import AutoDiagnosisPolicy, PolicyLimits
from app.workers.diagnosis_worker import DiagnosisWorker
from app.workflows.diagnosis_workflow import DiagnosisWorkflow


@pytest_asyncio.fixture
async def diag_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session:
        session.add_all(
            [
                Tenant(id="tenant-a", name="Tenant A", slug="tenant-a"),
                Incident(
                    id="inc-firing",
                    tenant_id="tenant-a",
                    alertmanager_group_key="gk-firing",
                    status="OPEN",
                    alertname="HighCPU",
                    service="order-api",
                    environment="production",
                    severity="critical",
                    target_identifiable=True,
                ),
                Alert(
                    tenant_id="tenant-a",
                    incident_id="inc-firing",
                    fingerprint="fp-1",
                    alertname="HighCPU",
                    status="firing",
                    service="order-api",
                    labels={"alertname": "HighCPU", "service": "order-api"},
                ),
                Incident(
                    id="inc-watchdog",
                    tenant_id="tenant-a",
                    alertmanager_group_key="gk-watchdog",
                    status="OPEN",
                    alertname="Watchdog",
                    service="prometheus",
                    target_identifiable=True,
                ),
                Incident(
                    id="inc-unidentifiable",
                    tenant_id="tenant-a",
                    alertmanager_group_key="gk-no-target",
                    status="OPEN",
                    alertname="MysteryAlert",
                    service="",
                    target_identifiable=False,
                ),
            ]
        )
        await session.commit()

    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_policy_excludes_watchdog_unidentifiable_and_prevents_concurrent_duplicate(diag_db):
    """策略应排除 Watchdog、无目标告警降级、禁止同一 Incident 并发重入并执行冷却。"""
    policy = AutoDiagnosisPolicy(PolicyLimits(cooldown_minutes=10))

    async with diag_db() as session:
        wd = (await session.execute(select(Incident).where(Incident.id == "inc-watchdog"))).scalar_one()
        d_wd = await policy.evaluate(session, incident=wd)
        assert d_wd.allowed is False
        assert "Watchdog" in d_wd.reason

        unid = (
            await session.execute(select(Incident).where(Incident.id == "inc-unidentifiable"))
        ).scalar_one()
        d_unid = await policy.evaluate(session, incident=unid)
        assert d_unid.allowed is False
        assert d_unid.mark_degraded is True

        inc = (await session.execute(select(Incident).where(Incident.id == "inc-firing"))).scalar_one()
        d_ok = await policy.evaluate(session, incident=inc)
        assert d_ok.allowed is True

        # 插入运行中任务后，同一 Incident 不可再并发启动
        session.add(
            DiagnosisRun(
                tenant_id="tenant-a",
                incident_id="inc-firing",
                service_name="order-api",
                status="EXECUTING",
            )
        )
        await session.commit()

        d_dup = await policy.evaluate(session, incident=inc)
        assert d_dup.allowed is False
        assert "运行中" in d_dup.reason


@pytest.mark.asyncio
async def test_workflow_degrades_gracefully_when_service_mapping_missing(diag_db):
    """缺少 ServiceMapping 时应跳过 CLS、采集告警证据并标记 DEGRADED 完成状态机。"""
    worker = DiagnosisWorker(session_factory=diag_db, workflow=DiagnosisWorkflow())
    run_id, status = await worker.trigger_for_incident(tenant_id="tenant-a", incident_id="inc-firing")
    assert run_id is not None
    assert status == "DEGRADED"

    async with diag_db() as session:
        evs = list((await session.execute(select(Evidence).where(Evidence.run_id == run_id))).scalars().all())
        source_types = {e.source_type for e in evs}
        assert "alert" in source_types
        assert "service_registry" in source_types
        assert "tencent_cls" not in source_types  # 缺映射不猜测 CLS

        steps = list(
            (await session.execute(select(DiagnosisStep).where(DiagnosisStep.run_id == run_id))).scalars().all()
        )
        assert len(steps) >= 5


@pytest.mark.asyncio
async def test_worker_timeout_and_api_cancel_retry(diag_db):
    """验证全局超时转 TIMEOUT，以及通过 API 取消运行中任务与重试失败任务。"""

    class SlowWorkflow(DiagnosisWorkflow):
        async def run(self, session: AsyncSession, run_id: str) -> DiagnosisRun:
            await asyncio.sleep(0.5)
            return await super().run(session, run_id)

    slow_worker = DiagnosisWorker(
        session_factory=diag_db,
        workflow=SlowWorkflow(),
        max_duration_seconds=0.05,
    )
    run_id, status = await slow_worker.trigger_for_incident(
        tenant_id="tenant-a", incident_id="inc-firing"
    )
    assert run_id is not None
    assert status == "TIMEOUT"

    # 通过 API 查询、重试 TIMEOUT 任务并取消新任务
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(diagnosis_runs_router, prefix="/api/v2")

    async def _override():
        async with diag_db() as s:
            yield s

    app.dependency_overrides[get_db_session] = _override
    admin_token = issue_access_token(user_id="adm", tenant_id="tenant-a", role="tenant_admin")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_get = await client.get(
            f"/api/v2/diagnosis-runs/{run_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_get.status_code == 200
        assert r_get.json()["status"] == "TIMEOUT"

        r_retry = await client.post(
            f"/api/v2/diagnosis-runs/{run_id}/retry",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_retry.status_code == 202
        new_run_id = r_retry.json()["id"]
        assert r_retry.json()["status"] == "PENDING"

        r_cancel = await client.post(
            f"/api/v2/diagnosis-runs/{new_run_id}/cancel",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_cancel.status_code == 200
        assert r_cancel.json()["status"] == "CANCELLED"
