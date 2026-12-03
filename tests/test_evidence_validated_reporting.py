"""M3 Change 2: validate-evidence-backed-diagnosis-report 单元测试"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v2.evidence import router as evidence_router
from app.core.auth import issue_access_token
from app.core.exceptions import register_exception_handlers
from app.db.base import Base
from app.db.models import AuditLog, DiagnosisRun, Evidence, Incident, OutboxEvent, Tenant
from app.db.session import get_db_session
from app.models.diagnosis_report import (
    CandidateRootCause,
    GroundedStatement,
    RemediationSuggestion,
    StructuredDiagnosisReport,
)
from app.services.report_generator import report_generator


@pytest_asyncio.fixture
async def report_db():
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
                    status="INVESTIGATING",
                    alertname="HighCPU",
                    service="order-api",
                ),
                DiagnosisRun(
                    id="run-a",
                    tenant_id="tenant-a",
                    incident_id="inc-a",
                    service_name="order-api",
                    status="VALIDATING",
                ),
                Evidence(
                    id="ev-valid-prom",
                    tenant_id="tenant-a",
                    run_id="run-a",
                    source_type="prometheus",
                    source_name="prom-a",
                    collection_status="SUCCESS",
                    summary="CPU 飙升至 95%",
                ),
                Evidence(
                    id="ev-failed-cls",
                    tenant_id="tenant-a",
                    run_id="run-a",
                    source_type="tencent_cls",
                    source_name="cls-a",
                    collection_status="TIMEOUT",
                    summary="CLS 查询超时",
                ),
                Evidence(
                    id="ev-tenant-b",
                    tenant_id="tenant-b",
                    run_id="run-b",
                    source_type="prometheus",
                    source_name="prom-b",
                    collection_status="SUCCESS",
                    summary="Tenant B 私有数据",
                ),
            ]
        )
        await session.commit()

    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_evidence_validator_blocks_fabricated_cross_tenant_and_cmdb_claims(report_db):
    """伪造 ID、失败 Evidence、跨租户 ID 及虚构 CMDB/发布陈述必须被拦截降级至未验证项。"""
    draft = StructuredDiagnosisReport(
        incident_summary="order-api CPU 告警诊断",
        confirmed_facts=[
            GroundedStatement(statement="order-api CPU 达到 95%", evidence_ids=["ev-valid-prom"]),
            GroundedStatement(statement="伪造的数据库死锁结论", evidence_ids=["ev-fake-999"]),
            GroundedStatement(statement="企图引用租户 B 证据", evidence_ids=["ev-tenant-b"]),
            GroundedStatement(statement="引用失败的 CLS 证据", evidence_ids=["ev-failed-cls"]),
            GroundedStatement(statement="经查发布平台十分钟前发布了新版本", evidence_ids=["ev-valid-prom"]),
        ],
        candidate_root_causes=[
            CandidateRootCause(
                hypothesis="高并发流量导致 CPU 饱和",
                confidence="medium",
                evidence_ids=["ev-valid-prom"],
            ),
            CandidateRootCause(
                hypothesis="无真实证据支撑的猜测",
                confidence="high",
                evidence_ids=["ev-nonexistent"],
            ),
        ],
        remediation_suggestions=[
            RemediationSuggestion(category="立即检查", action="检查 order-api 热点线程栈"),
            RemediationSuggestion(category="高风险操作", action="人工评估是否扩容副本数"),
        ],
    )

    async with report_db() as session:
        run = (await session.execute(select(DiagnosisRun).where(DiagnosisRun.id == "run-a"))).scalar_one()
        saved = await report_generator.finalize_report(session, run=run, draft=draft)

        assert saved.validation_passed is False
        assert saved.cited_evidence_ids == ["ev-valid-prom"]
        payload = saved.structured_payload
        # 仅保留 1 条合法事实和 1 条合法候选根因
        assert len(payload["confirmed_facts"]) == 1
        assert len(payload["candidate_root_causes"]) == 1
        # 失败的 CLS 与被降级断言全部进入未验证项
        unverified_text = " ".join(payload["unverified_items"])
        assert "CLS 查询超时" in unverified_text
        assert "伪造的数据库死锁结论" in unverified_text
        assert "经查发布平台" in unverified_text
        # 渲染 Markdown 包含 10 大区块且已写入 Outbox
        assert "## 7. 未验证项" in saved.markdown_content
        assert "## 10. Evidence ID 列表" in saved.markdown_content
        outbox = (await session.execute(select(OutboxEvent))).scalar_one()
        assert outbox.event_type == "diagnosis.report.ready"


@pytest.mark.asyncio
async def test_evidence_endpoint_enforces_tenant_isolation(report_db):
    """GET /api/v2/evidence/{id} 仅返回本租户证据，跨租户访问返回 403 并记审计日志。"""
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(evidence_router, prefix="/api/v2")

    async def _override():
        async with report_db() as s:
            yield s

    app.dependency_overrides[get_db_session] = _override
    token_a = issue_access_token(user_id="u-a", tenant_id="tenant-a", role="tenant_viewer")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_ok = await client.get(
            "/api/v2/evidence/ev-valid-prom",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["summary"] == "CPU 飙升至 95%"

        r_cross = await client.get(
            "/api/v2/evidence/ev-tenant-b",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert r_cross.status_code == 403
        assert r_cross.json()["code"] == "CROSS_TENANT_FORBIDDEN"

    async with report_db() as session:
        logs = list((await session.execute(select(AuditLog))).scalars().all())
        assert any(l.action == "evidence.read" and l.outcome == "DENIED" for l in logs)
