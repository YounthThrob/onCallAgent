"""v2 通知记录查询与死信人工重放接口（GET /api/v2/notifications & POST /{id}/replay）"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, require_role
from app.core.exceptions import AppError, get_request_id
from app.db.models import Notification, OutboxEvent
from app.db.repositories import TenantScopedRepository
from app.db.session import get_db_session
from app.services.audit_service import audit_service

router = APIRouter()
_notif_repo = TenantScopedRepository(Notification)


class NotificationOut(BaseModel):
    id: str
    tenant_id: str
    incident_id: str
    event_id: str
    notification_type: str
    channel: str
    status: str
    retry_count: int
    target_summary: str
    last_error: Optional[str]


def _to_out(n: Notification) -> NotificationOut:
    return NotificationOut(
        id=n.id,
        tenant_id=n.tenant_id,
        incident_id=n.incident_id,
        event_id=n.event_id,
        notification_type=n.notification_type,
        channel=n.channel,
        status=n.status,
        retry_count=n.retry_count,
        target_summary=n.target_summary,
        last_error=n.last_error,
    )


@router.get("/notifications", response_model=list[NotificationOut])
async def list_notifications(
    status: Optional[str] = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[NotificationOut]:
    stmt = (
        select(Notification)
        .where(Notification.tenant_id == principal.tenant_id)
        .order_by(Notification.created_at.desc())
        .limit(100)
    )
    if status:
        stmt = stmt.where(Notification.status == status)
    rows = list((await session.execute(stmt)).scalars().all())
    return [_to_out(r) for r in rows]


@router.post("/notifications/{notification_id}/replay", response_model=NotificationOut, status_code=202)
async def replay_failed_notification(
    notification_id: str,
    request: Request,
    principal: Principal = Depends(require_role("platform_admin", "tenant_admin")),
    session: AsyncSession = Depends(get_db_session),
) -> NotificationOut:
    """对本租户 FAILED / DLQ 状态的通知执行可审计人工重放。"""
    notif = await _notif_repo.get_by_id(session, principal.tenant_id, notification_id)
    if notif is None:
        if await _notif_repo.exists_in_other_tenant(session, principal.tenant_id, notification_id):
            await audit_service.record(
                session,
                principal=principal,
                action="notification.replay",
                resource_type="notification",
                resource_id=notification_id,
                outcome="DENIED",
                request_id=get_request_id(request),
                details={"reason": "cross_tenant_access_blocked"},
            )
            raise AppError(status_code=403, code="CROSS_TENANT_FORBIDDEN", message="无权重放其他租户通知")
        raise AppError(status_code=404, code="NOTIFICATION_NOT_FOUND", message=f"未找到通知: {notification_id}")

    if notif.status not in ("FAILED", "DLQ"):
        raise AppError(
            status_code=409,
            code="NOTIFICATION_NOT_REPLAYABLE",
            message=f"仅 FAILED/DLQ 状态允许重放，当前为 '{notif.status}'",
        )

    notif.status = "PENDING"
    notif.last_error = None
    outbox = OutboxEvent(
        tenant_id=notif.tenant_id,
        event_type=f"notification.replay.{notif.channel}",
        aggregate_type="notification",
        aggregate_id=notif.id,
        idempotency_key=f"replay:{notif.tenant_id}:{notif.id}:{notif.retry_count + 1}",
        payload={
            "notification_id": notif.id,
            "tenant_id": notif.tenant_id,
            "incident_id": notif.incident_id,
            "channel": notif.channel,
            "event_id": notif.event_id,
        },
        status="PENDING",
    )
    session.add(outbox)
    await session.flush()

    await audit_service.record(
        session,
        principal=principal,
        action="notification.replay",
        resource_type="notification",
        resource_id=notif.id,
        outcome="ALLOWED",
        request_id=get_request_id(request),
        details={"channel": notif.channel},
    )
    return _to_out(notif)
