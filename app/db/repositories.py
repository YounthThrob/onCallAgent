"""租户隔离仓储基类与 Incident 仓储

强制所有查询方法以 tenant_id 为首参并在 SQL WHERE 中拼入 tenant_id 过滤条件。
"""

from __future__ import annotations

from typing import Generic, Optional, Sequence, Type, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Incident

ModelT = TypeVar("ModelT")


class TenantScopedRepository(Generic[ModelT]):
    """强制租户隔离的通用仓储基类。"""

    def __init__(self, model: Type[ModelT]):
        self.model = model

    async def get_by_id(
        self,
        session: AsyncSession,
        tenant_id: str,
        resource_id: str,
    ) -> Optional[ModelT]:
        stmt = select(self.model).where(
            self.model.tenant_id == tenant_id,  # type: ignore[attr-defined]
            self.model.id == resource_id,  # type: ignore[attr-defined]
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def exists_in_other_tenant(
        self,
        session: AsyncSession,
        tenant_id: str,
        resource_id: str,
    ) -> bool:
        """用于安全审计：检测是否发生跨租户越权探测。"""
        stmt = select(self.model.id).where(  # type: ignore[attr-defined]
            self.model.id == resource_id,  # type: ignore[attr-defined]
            self.model.tenant_id != tenant_id,  # type: ignore[attr-defined]
        )
        return (await session.execute(stmt)).scalar_one_or_none() is not None


class IncidentRepository(TenantScopedRepository[Incident]):
    """Incident 租户隔离仓储"""

    def __init__(self):
        super().__init__(Incident)

    async def list_by_tenant(
        self,
        session: AsyncSession,
        tenant_id: str,
        *,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[Incident]:
        stmt = (
            select(Incident)
            .where(Incident.tenant_id == tenant_id)
            .order_by(Incident.last_updated_at.desc())
            .limit(min(limit, 200))
            .offset(max(offset, 0))
        )
        if status:
            stmt = stmt.where(Incident.status == status)
        return list((await session.execute(stmt)).scalars().all())


incident_repository = IncidentRepository()
