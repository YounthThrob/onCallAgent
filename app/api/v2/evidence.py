"""v2 证据溯源查询接口（GET /api/v2/evidence/{id}，严格租户隔离与跨租户审计）"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal
from app.core.exceptions import AppError, get_request_id
from app.db.models import Evidence
from app.db.repositories import TenantScopedRepository
from app.db.session import get_db_session
from app.services.audit_service import audit_service

router = APIRouter()
_evidence_repo = TenantScopedRepository(Evidence)


class EvidenceOut(BaseModel):
    id: str
    tenant_id: str
    run_id: str
    source_type: str
    source_name: str
    query_parameters: dict[str, Any]
    time_range: dict[str, Any]
    collection_status: str
    summary: str
    raw_result_reference: dict[str, Any]


@router.get("/evidence/{evidence_id}", response_model=EvidenceOut)
async def get_evidence(
    evidence_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> EvidenceOut:
    ev = await _evidence_repo.get_by_id(session, principal.tenant_id, evidence_id)
    if ev is not None:
        return EvidenceOut(
            id=ev.id,
            tenant_id=ev.tenant_id,
            run_id=ev.run_id,
            source_type=ev.source_type,
            source_name=ev.source_name,
            query_parameters=dict(ev.query_parameters or {}),
            time_range=dict(ev.time_range or {}),
            collection_status=ev.collection_status,
            summary=ev.summary,
            raw_result_reference=dict(ev.raw_result_reference or {}),
        )

    if await _evidence_repo.exists_in_other_tenant(session, principal.tenant_id, evidence_id):
        await audit_service.record(
            session,
            principal=principal,
            action="evidence.read",
            resource_type="evidence",
            resource_id=evidence_id,
            outcome="DENIED",
            request_id=get_request_id(request),
            details={"reason": "cross_tenant_access_blocked"},
        )
        raise AppError(status_code=403, code="CROSS_TENANT_FORBIDDEN", message="无权访问其他租户的证据")

    raise AppError(status_code=404, code="EVIDENCE_NOT_FOUND", message=f"未找到证据: {evidence_id}")
