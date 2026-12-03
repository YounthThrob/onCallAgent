"""M3 Change 1: enforce-tool-gateway-and-agent-budgets 单元测试"""

from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent.budget_guard import BudgetGuard, BudgetLimits
from app.agent.diagnosis_agent import (
    AgentProposedCall,
    AgentStepDecision,
    RestrictedDiagnosisAgent,
)
from app.agent.tool_gateway import ToolAuthorizationContext, ToolGateway
from app.db.base import Base
from app.db.models import DiagnosisRun, Evidence, Incident, Tenant, ToolInvocation


@pytest_asyncio.fixture
async def gw_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session:
        session.add_all(
            [
                Tenant(id="tenant-a", name="Tenant A", slug="tenant-a"),
                Incident(
                    id="inc-1",
                    tenant_id="tenant-a",
                    alertmanager_group_key="gk-1",
                    status="INVESTIGATING",
                    alertname="HighLatency",
                    service="order-api",
                ),
                DiagnosisRun(
                    id="run-1",
                    tenant_id="tenant-a",
                    incident_id="inc-1",
                    service_name="order-api",
                    status="EXECUTING",
                ),
            ]
        )
        await session.commit()

    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_tool_gateway_denies_write_tool_cross_tenant_and_unauthorized_topic(gw_db):
    """ToolGateway 必须拒绝写工具、跨租户参数与未授权 Topic，并在 tool_invocations 留痕。"""
    gw = ToolGateway()
    ctx = ToolAuthorizationContext(
        tenant_id="tenant-a",
        run_id="run-1",
        authorized_topic_id="topic-order-001",
        authorized_service="order-api",
    )

    called = False

    async def dummy_handler(args):
        nonlocal called
        called = True
        return {"ok": True}

    async with gw_db() as session:
        # 1. 写操作工具被拒绝
        r_write = await gw.execute(
            session,
            ctx=ctx,
            tool_name="restart_kubernetes_pod",
            arguments={"pod": "order-1"},
            handler=dummy_handler,
        )
        assert r_write.allowed is False
        assert r_write.status == "DENIED"

        # 2. 跨租户参数被拒绝
        r_cross = await gw.execute(
            session,
            ctx=ctx,
            tool_name="query_prometheus_instant",
            arguments={"tenant_id": "tenant-b", "promql": "up"},
            handler=dummy_handler,
        )
        assert r_cross.allowed is False
        assert "跨租户" in r_cross.reason

        # 3. 未授权 CLS Topic 被拒绝
        r_topic = await gw.execute(
            session,
            ctx=ctx,
            tool_name="search_tencent_cls_logs",
            arguments={"topic_id": "topic-payment-999", "query": "ERROR"},
            handler=dummy_handler,
        )
        assert r_topic.allowed is False
        assert "未授权 CLS Topic" in r_topic.reason
        assert called is False

        # 4. 合法只读调用放行
        r_ok = await gw.execute(
            session,
            ctx=ctx,
            tool_name="search_tencent_cls_logs",
            arguments={"topic_id": "topic-order-001", "query": "ERROR"},
            handler=dummy_handler,
        )
        assert r_ok.allowed is True
        assert r_ok.status == "SUCCESS"
        assert called is True
        await session.commit()

        invs = list((await session.execute(select(ToolInvocation))).scalars().all())
        assert len(invs) == 4
        assert sum(1 for i in invs if i.decision == "DENIED") == 3
        assert sum(1 for i in invs if i.decision == "ALLOWED") == 1


@pytest.mark.asyncio
async def test_restricted_agent_degrades_on_budget_hard_limit_and_alerts_soft_limit(gw_db):
    """触达单次工具上限或租户每日 Token 硬上限时自动降级并保留已收集证据；软上限触发预警。"""
    agent = RestrictedDiagnosisAgent()
    ctx = ToolAuthorizationContext(
        tenant_id="tenant-a",
        run_id="run-1",
        authorized_topic_id="topic-order-001",
    )

    # 设置低阈值：软限制 1000 tokens，硬限制 1500 tokens，最多 2 次工具调用
    budget = BudgetGuard(
        limits=BudgetLimits(
            max_agent_steps=8,
            max_tool_calls=2,
            tenant_daily_token_soft_limit=1000,
            tenant_daily_token_hard_limit=1500,
        ),
        tenant_daily_tokens_used=900,
    )

    step_counter = 0

    async def planner_fn(_notes):
        nonlocal step_counter
        step_counter += 1
        return AgentStepDecision(
            done=False,
            tokens_used=300,  # 第 1 步后 1200 (>=1000 触发软上限)，第 2 步后 1500 (>=1500 触发硬上限)
            proposed_calls=[
                AgentProposedCall(
                    tool_name="search_tencent_cls_logs",
                    arguments={"topic_id": "topic-order-001", "query": "ERROR"},
                )
            ],
            hypothesis_note=f"假设 {step_counter}",
        )

    async def cls_handler(_args):
        return [{"msg": "ERROR timeout"}]

    async with gw_db() as session:
        run = (await session.execute(select(DiagnosisRun).where(DiagnosisRun.id == "run-1"))).scalar_one()
        outcome = await agent.run_bounded(
            session,
            run=run,
            auth_ctx=ctx,
            budget=budget,
            planner_fn=planner_fn,
            tool_handlers={"search_tencent_cls_logs": cls_handler},
        )
        await session.commit()

        assert outcome.soft_limit_alert is True
        assert outcome.degraded is True
        assert "硬上限" in outcome.degraded_reason
        assert run.total_tokens == 600
        # 已收集的证据完整保留
        evs = list((await session.execute(select(Evidence).where(Evidence.run_id == "run-1"))).scalars().all())
        assert len(evs) >= 1
