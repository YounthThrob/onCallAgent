"""Diagnosis Worker：消费告警诊断事件、执行准入策略与 5 分钟全局超时保护"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Optional

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import DiagnosisRun, Incident
from app.db.session import get_session_factory
from app.services.auto_diagnosis_policy import AutoDiagnosisPolicy, auto_diagnosis_policy
from app.workflows.diagnosis_workflow import DiagnosisWorkflow, diagnosis_workflow


class DiagnosisWorker:
    """自动化诊断异步消费者（含全局超时熔断与协同取消）"""

    def __init__(
        self,
        session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
        policy: Optional[AutoDiagnosisPolicy] = None,
        workflow: Optional[DiagnosisWorkflow] = None,
        max_duration_seconds: float = 300.0,
    ):
        self.session_factory = session_factory or get_session_factory()
        self.policy = policy or auto_diagnosis_policy
        self.workflow = workflow or diagnosis_workflow
        self.max_duration_seconds = max_duration_seconds

    async def trigger_for_incident(
        self,
        *,
        tenant_id: str,
        incident_id: str,
        overload_protection: bool = False,
    ) -> tuple[Optional[str], str]:
        """评估准入策略并在通过时创建并执行 DiagnosisRun，返回 (run_id, status_or_reason)。"""
        async with self.session_factory() as session:
            incident = (
                await session.execute(
                    select(Incident).where(
                        Incident.tenant_id == tenant_id,
                        Incident.id == incident_id,
                    )
                )
            ).scalar_one_or_none()
            if incident is None:
                return None, "INCIDENT_NOT_FOUND"

            decision = await self.policy.evaluate(
                session, incident=incident, overload_protection=overload_protection
            )
            if not decision.allowed:
                if decision.mark_degraded:
                    run = DiagnosisRun(
                        tenant_id=tenant_id,
                        incident_id=incident_id,
                        service_name=incident.service,
                        status="DEGRADED",
                        degraded_reason=decision.reason,
                        finished_at=datetime.now(timezone.utc),
                    )
                    session.add(run)
                    await session.commit()
                    return run.id, "DEGRADED"
                logger.info(f"自动诊断跳过: incident={incident_id}, reason={decision.reason}")
                return None, decision.reason

            run = DiagnosisRun(
                tenant_id=tenant_id,
                incident_id=incident_id,
                service_name=incident.service,
                status="PENDING",
            )
            session.add(run)
            await session.commit()
            run_id = run.id

        return await self.execute_run(run_id)

    async def execute_run(self, run_id: str) -> tuple[str, str]:
        """带全局超时保护地执行已创建的 DiagnosisRun。"""
        async with self.session_factory() as session:
            try:
                run = await asyncio.wait_for(
                    self.workflow.run(session, run_id),
                    timeout=self.max_duration_seconds,
                )
                return run.id, run.status
            except asyncio.TimeoutError:
                run = (
                    await session.execute(select(DiagnosisRun).where(DiagnosisRun.id == run_id))
                ).scalar_one()
                run.status = "TIMEOUT"
                run.error_message = f"诊断超过全局最大时长限制 ({self.max_duration_seconds}s)"
                run.finished_at = datetime.now(timezone.utc)
                await session.commit()
                return run.id, "TIMEOUT"
            except Exception as exc:
                run = (
                    await session.execute(select(DiagnosisRun).where(DiagnosisRun.id == run_id))
                ).scalar_one()
                run.status = "FAILED"
                run.error_message = str(exc)[:500]
                run.finished_at = datetime.now(timezone.utc)
                await session.commit()
                return run.id, "FAILED"
