"""v2 诊断任务管理接口（查询、事件流、取消、重试；不支持手工新建任意任务）"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, require_role
from app.core.exceptions import AppError, get_request_id
from app.db.models import ACTIVE_DIAGNOSIS_STATUSES, DiagnosisRun, DiagnosisStep
from app.db.repositories import TenantScopedRepository
from app.db.session import get_db_session
from app.services.audit_service import audit_service

router = APIRouter()
_run_repo = TenantScopedRepository(DiagnosisRun)


class DiagnosisRunOut(BaseModel):
    id: str
    tenant_id: str
    incident_id: str
    service_name: str
    workflow_version: str
    status: str
    degraded_reason: str
    error_message: Optional[str]
    trace_id: str
    total_tokens: int
    tool_call_count: int
    agent_step_count: int


class DiagnosisStepOut(BaseModel):
    id: str
    seq: int
    stage: str
    status: str
    summary: str
    details: dict[str, Any]


def _to_run_out(r: DiagnosisRun) -> DiagnosisRunOut:
    return DiagnosisRunOut(
        id=r.id,
        tenant_id=r.tenant_id,
        incident_id=r.incident_id,
        service_name=r.service_name,
        workflow_version=r.workflow_version,
        status=r.status,
        degraded_reason=r.degraded_reason,
        error_message=r.error_message,
        trace_id=r.trace_id,
        total_tokens=r.total_tokens,
        tool_call_count=r.tool_call_count,
        agent_step_count=r.agent_step_count,
    )


async def _get_owned_run(
    session: AsyncSession,
    principal: Principal,
    run_id: str,
    request_id: str,
    action: str,
) -> DiagnosisRun:
    run = await _run_repo.get_by_id(session, principal.tenant_id, run_id)
    if run is not None:
        return run
    if await _run_repo.exists_in_other_tenant(session, principal.tenant_id, run_id):
        await audit_service.record(
            session,
            principal=principal,
            action=action,
            resource_type="diagnosis_run",
            resource_id=run_id,
            outcome="DENIED",
            request_id=request_id,
            details={"reason": "cross_tenant_access_blocked"},
        )
        raise AppError(status_code=403, code="CROSS_TENANT_FORBIDDEN", message="无权访问其他租户的诊断任务")
    raise AppError(status_code=404, code="DIAGNOSIS_RUN_NOT_FOUND", message=f"未找到诊断任务: {run_id}")


@router.get("/diagnosis-runs/{run_id}", response_model=DiagnosisRunOut)
async def get_diagnosis_run(
    run_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> DiagnosisRunOut:
    run = await _get_owned_run(session, principal, run_id, get_request_id(request), "diagnosis_run.read")
    return _to_run_out(run)


@router.get("/diagnosis-runs/{run_id}/events", response_model=list[DiagnosisStepOut])
async def get_diagnosis_run_events(
    run_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[DiagnosisStepOut]:
    run = await _get_owned_run(session, principal, run_id, get_request_id(request), "diagnosis_run.events")
    steps = list(
        (
            await session.execute(
                select(DiagnosisStep)
                .where(DiagnosisStep.tenant_id == principal.tenant_id, DiagnosisStep.run_id == run.id)
                .order_by(DiagnosisStep.seq.asc())
            )
        )
        .scalars()
        .all()
    )
    return [
        DiagnosisStepOut(
            id=s.id,
            seq=s.seq,
            stage=s.stage,
            status=s.status,
            summary=s.summary,
            details=dict(s.details or {}),
        )
        for s in steps
    ]


@router.post("/diagnosis-runs/{run_id}/cancel", response_model=DiagnosisRunOut)
async def cancel_diagnosis_run(
    run_id: str,
    request: Request,
    principal: Principal = Depends(require_role("platform_admin", "tenant_admin")),
    session: AsyncSession = Depends(get_db_session),
) -> DiagnosisRunOut:
    run = await _get_owned_run(session, principal, run_id, get_request_id(request), "diagnosis_run.cancel")
    if run.status not in ACTIVE_DIAGNOSIS_STATUSES:
        raise AppError(
            status_code=409,
            code="DIAGNOSIS_RUN_NOT_CANCELLABLE",
            message=f"当前状态 '{run.status}' 不可取消",
        )
    run.status = "CANCELLED"
    run.finished_at = datetime.now(timezone.utc)
    await audit_service.record(
        session,
        principal=principal,
        action="diagnosis_run.cancel",
        resource_type="diagnosis_run",
        resource_id=run.id,
        outcome="ALLOWED",
        request_id=get_request_id(request),
    )
    return _to_run_out(run)


@router.post("/diagnosis-runs/{run_id}/retry", response_model=DiagnosisRunOut, status_code=202)
async def retry_diagnosis_run(
    run_id: str,
    request: Request,
    principal: Principal = Depends(require_role("platform_admin", "tenant_admin")),
    session: AsyncSession = Depends(get_db_session),
) -> DiagnosisRunOut:
    old_run = await _get_owned_run(session, principal, run_id, get_request_id(request), "diagnosis_run.retry")
    if old_run.status not in ("FAILED", "TIMEOUT", "CANCELLED"):
        raise AppError(
            status_code=409,
            code="DIAGNOSIS_RUN_NOT_RETRYABLE",
            message=f"仅 FAILED/TIMEOUT/CANCELLED 状态允许重试，当前为 '{old_run.status}'",
        )

    new_run = DiagnosisRun(
        tenant_id=old_run.tenant_id,
        incident_id=old_run.incident_id,
        service_name=old_run.service_name,
        workflow_version=old_run.workflow_version,
        status="PENDING",
    )
    session.add(new_run)
    await session.flush()
    await audit_service.record(
        session,
        principal=principal,
        action="diagnosis_run.retry",
        resource_type="diagnosis_run",
        resource_id=new_run.id,
        outcome="ALLOWED",
        request_id=get_request_id(request),
        details={"retried_from": old_run.id},
    )
    return _to_run_out(new_run)
