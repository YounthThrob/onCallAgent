"""Service Registry Lite 服务层（确定性解析与 PromQL 选择器安全校验）"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal
from app.core.exceptions import AppError
from app.db.models import ServiceMapping
from app.db.repositories import TenantScopedRepository
from app.services.audit_service import audit_service

_PROM_LABEL_KEY_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_FORBIDDEN_SELECTOR_CHARS = ('"', "\n", "\r", "{", "}", "`")


def validate_prometheus_selectors(selectors: dict[str, str]) -> dict[str, str]:
    """校验 Prometheus 标签选择器键值，防止 PromQL 注入。"""
    cleaned: dict[str, str] = {}
    for k, v in selectors.items():
        if not isinstance(k, str) or not _PROM_LABEL_KEY_RE.match(k):
            raise AppError(
                status_code=422,
                code="INVALID_PROMETHEUS_SELECTOR",
                message=f"非法的 Prometheus 标签键: {k!r}",
            )
        if not isinstance(v, str) or any(ch in v for ch in _FORBIDDEN_SELECTOR_CHARS):
            raise AppError(
                status_code=422,
                code="INVALID_PROMETHEUS_SELECTOR",
                message=f"Prometheus 标签值包含非法字符: key={k!r}",
            )
        cleaned[k] = v.strip()
    return cleaned


@dataclass(frozen=True)
class ServiceResolutionResult:
    """确定性服务目录解析结果（缺失时绝不猜测或回退到其他 Topic）。"""

    mapped: bool
    mapping: Optional[ServiceMapping] = None
    reason: str = ""


class ServiceRegistryService:
    """租户隔离的服务目录管理与确定性解析服务"""

    def __init__(self) -> None:
        self._repo = TenantScopedRepository(ServiceMapping)

    async def resolve(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        service_name: str,
        environment: str = "production",
    ) -> ServiceResolutionResult:
        """按 (tenant_id, service_name, environment) 严格精准匹配已启用的映射。"""
        svc = (service_name or "").strip()
        env = (environment or "production").strip()
        if not svc:
            return ServiceResolutionResult(
                mapped=False,
                mapping=None,
                reason="缺少服务标识，无法解析服务与日志主题映射",
            )

        stmt = select(ServiceMapping).where(
            ServiceMapping.tenant_id == tenant_id,
            ServiceMapping.service_name == svc,
            ServiceMapping.environment == env,
            ServiceMapping.enabled.is_(True),
        )
        mapping = (await session.execute(stmt)).scalar_one_or_none()
        if mapping is None:
            return ServiceResolutionResult(
                mapped=False,
                mapping=None,
                reason=f"缺少服务与日志主题映射: service={svc}, environment={env}",
            )
        return ServiceResolutionResult(mapped=True, mapping=mapping, reason="")

    async def list_mappings(
        self,
        session: AsyncSession,
        tenant_id: str,
        *,
        enabled_only: bool = False,
    ) -> Sequence[ServiceMapping]:
        stmt = (
            select(ServiceMapping)
            .where(ServiceMapping.tenant_id == tenant_id)
            .order_by(ServiceMapping.service_name.asc(), ServiceMapping.environment.asc())
        )
        if enabled_only:
            stmt = stmt.where(ServiceMapping.enabled.is_(True))
        return list((await session.execute(stmt)).scalars().all())

    async def create_mapping(
        self,
        session: AsyncSession,
        *,
        principal: Principal,
        service_name: str,
        environment: str,
        prometheus_label_selectors: dict[str, str],
        cls_region: str,
        cls_logset_id: str,
        cls_topic_id: str,
        cls_query_template: str = "",
        contact_group_id: Optional[str] = None,
        enabled: bool = True,
        request_id: str = "",
    ) -> ServiceMapping:
        selectors = validate_prometheus_selectors(prometheus_label_selectors)
        mapping = ServiceMapping(
            tenant_id=principal.tenant_id,
            service_name=service_name.strip(),
            environment=environment.strip(),
            prometheus_label_selectors=selectors,
            cls_region=cls_region.strip(),
            cls_logset_id=cls_logset_id.strip(),
            cls_topic_id=cls_topic_id.strip(),
            cls_query_template=cls_query_template.strip(),
            contact_group_id=contact_group_id,
            enabled=enabled,
        )
        session.add(mapping)
        try:
            await session.flush()
        except IntegrityError as exc:
            await session.rollback()
            raise AppError(
                status_code=409,
                code="SERVICE_MAPPING_CONFLICT",
                message=f"服务映射已存在: {service_name} ({environment})",
            ) from exc

        await audit_service.record(
            session,
            principal=principal,
            action="service_mapping.create",
            resource_type="service_mapping",
            resource_id=mapping.id,
            outcome="ALLOWED",
            request_id=request_id,
            details={"service_name": mapping.service_name, "environment": mapping.environment},
        )
        return mapping

    async def update_mapping(
        self,
        session: AsyncSession,
        *,
        principal: Principal,
        mapping_id: str,
        updates: dict,
        request_id: str = "",
    ) -> ServiceMapping:
        mapping = await self._repo.get_by_id(session, principal.tenant_id, mapping_id)
        if mapping is None:
            if await self._repo.exists_in_other_tenant(session, principal.tenant_id, mapping_id):
                await audit_service.record(
                    session,
                    principal=principal,
                    action="service_mapping.update",
                    resource_type="service_mapping",
                    resource_id=mapping_id,
                    outcome="DENIED",
                    request_id=request_id,
                    details={"reason": "cross_tenant_access_blocked"},
                )
                raise AppError(
                    status_code=403,
                    code="CROSS_TENANT_FORBIDDEN",
                    message="无权修改其他租户的服务映射",
                )
            raise AppError(
                status_code=404,
                code="SERVICE_MAPPING_NOT_FOUND",
                message=f"未找到服务映射: {mapping_id}",
            )

        if "prometheus_label_selectors" in updates and updates["prometheus_label_selectors"] is not None:
            updates["prometheus_label_selectors"] = validate_prometheus_selectors(
                updates["prometheus_label_selectors"]
            )

        for field, value in updates.items():
            if value is not None and hasattr(mapping, field):
                setattr(mapping, field, value)

        try:
            await session.flush()
        except IntegrityError as exc:
            await session.rollback()
            raise AppError(
                status_code=409,
                code="SERVICE_MAPPING_CONFLICT",
                message="更新后与已有服务映射唯一键冲突",
            ) from exc

        await audit_service.record(
            session,
            principal=principal,
            action="service_mapping.update",
            resource_type="service_mapping",
            resource_id=mapping.id,
            outcome="ALLOWED",
            request_id=request_id,
            details={"updated_fields": sorted(updates.keys())},
        )
        return mapping

    async def disable_mapping(
        self,
        session: AsyncSession,
        *,
        principal: Principal,
        mapping_id: str,
        request_id: str = "",
    ) -> ServiceMapping:
        return await self.update_mapping(
            session,
            principal=principal,
            mapping_id=mapping_id,
            updates={"enabled": False},
            request_id=request_id,
        )


service_registry_service = ServiceRegistryService()
