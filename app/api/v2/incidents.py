"""v2 Incident 租户隔离查询与状态管理接口"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, require_role
from app.core.exceptions import AppError, get_request_id
from app.db.repositories import incident_repository
from app.db.session import get_db_session
from app.services.audit_service import audit_service

router = APIRouter()


class IncidentOut(BaseModel):
    id: str
    tenant_id: str
    alertmanager_group_key: str
    status: str
    alertname: str
    service: str
    environment: str
    severity: str
    target_identifiable: bool
    summary: str
    firing_alert_count: int
    resolved_alert_count: int


class IncidentListResponse(BaseModel):
    items: list[IncidentOut]
    total: int


class CloseIncidentResponse(BaseModel):
    id: str
    status: str


def _to_out(inc) -> IncidentOut:
    return IncidentOut(
        id=inc.id,
        tenant_id=inc.tenant_id,
        alertmanager_group_key=inc.alertmanager_group_key,
        status=inc.status,
        alertname=inc.alertname,
        service=inc.service,
        environment=inc.environment,
        severity=inc.severity,
        target_identifiable=inc.target_identifiable,
        summary=inc.summary,
        firing_alert_count=inc.firing_alert_count,
        resolved_alert_count=inc.resolved_alert_count,
    )


@router.get("/incidents", response_model=IncidentListResponse)
async def list_incidents(
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> IncidentListResponse:
    """仅返回当前已认证主体所属 tenant_id 的 Incident 列表。"""
    incidents = await incident_repository.list_by_tenant(
        session,
        principal.tenant_id,
        status=status,
        limit=limit,
        offset=offset,
    )
    items = [_to_out(i) for i in incidents]
    return IncidentListResponse(items=items, total=len(items))


@router.get("/incidents/{incident_id}", response_model=IncidentOut)
async def get_incident(
    incident_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> IncidentOut:
    """获取单条 Incident 详情；跨租户访问将被拒绝并写入 AuditLog。"""
    inc = await incident_repository.get_by_id(session, principal.tenant_id, incident_id)
    if inc is not None:
        return _to_out(inc)

    # 检测是否属于跨租户越权探测并记录安全审计
    if await incident_repository.exists_in_other_tenant(session, principal.tenant_id, incident_id):
        await audit_service.record(
            session,
            principal=principal,
            action="incident.read",
            resource_type="incident",
            resource_id=incident_id,
            outcome="DENIED",
            request_id=get_request_id(request),
            details={"reason": "cross_tenant_access_blocked"},
        )
        raise AppError(
            status_code=403,
            code="CROSS_TENANT_FORBIDDEN",
            message="无权访问其他租户的资源",
        )

    raise AppError(
        status_code=404,
        code="INCIDENT_NOT_FOUND",
        message=f"未找到 Incident: {incident_id}",
    )


@router.post("/incidents/{incident_id}/close", response_model=CloseIncidentResponse)
async def close_incident(
    incident_id: str,
    request: Request,
    principal: Principal = Depends(require_role("platform_admin", "tenant_admin")),
    session: AsyncSession = Depends(get_db_session),
) -> CloseIncidentResponse:
    """关闭本租户 Incident（受 tenant_admin/platform_admin RBAC 保护并记录审计）。"""
    inc = await incident_repository.get_by_id(session, principal.tenant_id, incident_id)
    if inc is None:
        if await incident_repository.exists_in_other_tenant(
            session, principal.tenant_id, incident_id
        ):
            await audit_service.record(
                session,
                principal=principal,
                action="incident.close",
                resource_type="incident",
                resource_id=incident_id,
                outcome="DENIED",
                request_id=get_request_id(request),
                details={"reason": "cross_tenant_access_blocked"},
            )
            raise AppError(
                status_code=403,
                code="CROSS_TENANT_FORBIDDEN",
                message="无权操作其他租户的资源",
            )
        raise AppError(
            status_code=404,
            code="INCIDENT_NOT_FOUND",
            message=f"未找到 Incident: {incident_id}",
        )

    inc.status = "CLOSED"
    await audit_service.record(
        session,
        principal=principal,
        action="incident.close",
        resource_type="incident",
        resource_id=incident_id,
        outcome="ALLOWED",
        request_id=get_request_id(request),
        details={"new_status": "CLOSED"},
    )
    return CloseIncidentResponse(id=inc.id, status=inc.status)
