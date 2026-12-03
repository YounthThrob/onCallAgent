"""安全与变更审计服务"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal
from app.db.models import AuditLog


class AuditService:
    """将配置变更与跨租户越权拦截持久化至 audit_logs。"""

    async def record(
        self,
        session: AsyncSession,
        *,
        principal: Optional[Principal],
        action: str,
        resource_type: str,
        resource_id: str = "",
        outcome: str = "ALLOWED",
        request_id: str = "",
        details: Optional[dict[str, Any]] = None,
        tenant_id_override: Optional[str] = None,
    ) -> AuditLog:
        entry = AuditLog(
            tenant_id=tenant_id_override or (principal.tenant_id if principal else "unknown"),
            actor_id=principal.user_id if principal else "anonymous",
            actor_role=principal.role if principal else "",
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            request_id=request_id,
            details=details or {},
        )
        session.add(entry)
        await session.commit()
        return entry


audit_service = AuditService()
