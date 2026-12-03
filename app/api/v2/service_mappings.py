"""v2 Service Registry Lite CRUD 路由（受 RBAC 与多租户隔离保护）"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, require_role
from app.core.exceptions import get_request_id
from app.db.session import get_db_session
from app.services.service_registry import service_registry_service

router = APIRouter()


class ServiceMappingCreateRequest(BaseModel):
    service_name: str = Field(..., min_length=1, max_length=128)
    environment: str = Field(default="production", min_length=1, max_length=64)
    prometheus_label_selectors: dict[str, str] = Field(default_factory=dict)
    cls_region: str = Field(default="", max_length=64)
    cls_logset_id: str = Field(default="", max_length=128)
    cls_topic_id: str = Field(default="", max_length=128)
    cls_query_template: str = Field(default="")
    contact_group_id: Optional[str] = None
    enabled: bool = True


class ServiceMappingUpdateRequest(BaseModel):
    prometheus_label_selectors: Optional[dict[str, str]] = None
    cls_region: Optional[str] = None
    cls_logset_id: Optional[str] = None
    cls_topic_id: Optional[str] = None
    cls_query_template: Optional[str] = None
    contact_group_id: Optional[str] = None
    enabled: Optional[bool] = None


class ServiceMappingOut(BaseModel):
    id: str
    tenant_id: str
    service_name: str
    environment: str
    prometheus_label_selectors: dict[str, str]
    cls_region: str
    cls_logset_id: str
    cls_topic_id: str
    cls_query_template: str
    contact_group_id: Optional[str]
    enabled: bool


def _to_out(m) -> ServiceMappingOut:
    return ServiceMappingOut(
        id=m.id,
        tenant_id=m.tenant_id,
        service_name=m.service_name,
        environment=m.environment,
        prometheus_label_selectors=dict(m.prometheus_label_selectors or {}),
        cls_region=m.cls_region,
        cls_logset_id=m.cls_logset_id,
        cls_topic_id=m.cls_topic_id,
        cls_query_template=m.cls_query_template,
        contact_group_id=m.contact_group_id,
        enabled=m.enabled,
    )


@router.get("/service-mappings", response_model=list[ServiceMappingOut])
async def list_service_mappings(
    enabled_only: bool = Query(default=False),
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[ServiceMappingOut]:
    rows = await service_registry_service.list_mappings(
        session, principal.tenant_id, enabled_only=enabled_only
    )
    return [_to_out(r) for r in rows]


@router.post("/service-mappings", response_model=ServiceMappingOut, status_code=201)
async def create_service_mapping(
    body: ServiceMappingCreateRequest,
    request: Request,
    principal: Principal = Depends(require_role("platform_admin", "tenant_admin")),
    session: AsyncSession = Depends(get_db_session),
) -> ServiceMappingOut:
    mapping = await service_registry_service.create_mapping(
        session,
        principal=principal,
        service_name=body.service_name,
        environment=body.environment,
        prometheus_label_selectors=body.prometheus_label_selectors,
        cls_region=body.cls_region,
        cls_logset_id=body.cls_logset_id,
        cls_topic_id=body.cls_topic_id,
        cls_query_template=body.cls_query_template,
        contact_group_id=body.contact_group_id,
        enabled=body.enabled,
        request_id=get_request_id(request),
    )
    return _to_out(mapping)


@router.put("/service-mappings/{mapping_id}", response_model=ServiceMappingOut)
async def update_service_mapping(
    mapping_id: str,
    body: ServiceMappingUpdateRequest,
    request: Request,
    principal: Principal = Depends(require_role("platform_admin", "tenant_admin")),
    session: AsyncSession = Depends(get_db_session),
) -> ServiceMappingOut:
    mapping = await service_registry_service.update_mapping(
        session,
        principal=principal,
        mapping_id=mapping_id,
        updates=body.model_dump(exclude_unset=True),
        request_id=get_request_id(request),
    )
    return _to_out(mapping)


@router.delete("/service-mappings/{mapping_id}", response_model=ServiceMappingOut)
async def disable_service_mapping(
    mapping_id: str,
    request: Request,
    principal: Principal = Depends(require_role("platform_admin", "tenant_admin")),
    session: AsyncSession = Depends(get_db_session),
) -> ServiceMappingOut:
    mapping = await service_registry_service.disable_mapping(
        session,
        principal=principal,
        mapping_id=mapping_id,
        request_id=get_request_id(request),
    )
    return _to_out(mapping)
