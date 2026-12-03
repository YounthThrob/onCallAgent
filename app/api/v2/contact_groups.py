"""v2 静态联系人组 CRUD 接口（手机号加密落库、接口脱敏返回、变更全量审计）"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, require_role
from app.core.crypto import decrypt_phone_numbers, encrypt_phone_numbers, mask_phone_number
from app.core.exceptions import AppError, get_request_id
from app.db.models import ContactGroup
from app.db.repositories import TenantScopedRepository
from app.db.session import get_db_session
from app.services.audit_service import audit_service

router = APIRouter()
_cg_repo = TenantScopedRepository(ContactGroup)


class ContactGroupCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    phone_numbers: list[str] = Field(default_factory=list)
    enabled: bool = True
    escalation_order: int = Field(default=1, ge=1, le=10)


class ContactGroupOut(BaseModel):
    id: str
    tenant_id: str
    name: str
    masked_phone_numbers: list[str]
    enabled: bool
    escalation_order: int


def _to_out(cg: ContactGroup) -> ContactGroupOut:
    phones = decrypt_phone_numbers(cg.phone_numbers_encrypted)
    return ContactGroupOut(
        id=cg.id,
        tenant_id=cg.tenant_id,
        name=cg.name,
        masked_phone_numbers=[mask_phone_number(p) for p in phones],
        enabled=cg.enabled,
        escalation_order=cg.escalation_order,
    )


@router.get("/contact-groups", response_model=list[ContactGroupOut])
async def list_contact_groups(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[ContactGroupOut]:
    rows = list(
        (
            await session.execute(
                select(ContactGroup)
                .where(ContactGroup.tenant_id == principal.tenant_id)
                .order_by(ContactGroup.escalation_order.asc())
            )
        )
        .scalars()
        .all()
    )
    return [_to_out(r) for r in rows]


@router.post("/contact-groups", response_model=ContactGroupOut, status_code=201)
async def create_contact_group(
    body: ContactGroupCreateRequest,
    request: Request,
    principal: Principal = Depends(require_role("platform_admin", "tenant_admin")),
    session: AsyncSession = Depends(get_db_session),
) -> ContactGroupOut:
    cg = ContactGroup(
        tenant_id=principal.tenant_id,
        name=body.name.strip(),
        phone_numbers_encrypted=encrypt_phone_numbers(body.phone_numbers),
        enabled=body.enabled,
        escalation_order=body.escalation_order,
    )
    session.add(cg)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(status_code=409, code="CONTACT_GROUP_CONFLICT", message="联系人组名称已存在") from exc

    await audit_service.record(
        session,
        principal=principal,
        action="contact_group.create",
        resource_type="contact_group",
        resource_id=cg.id,
        outcome="ALLOWED",
        request_id=get_request_id(request),
        details={"name": cg.name, "phone_count": len(body.phone_numbers)},
    )
    return _to_out(cg)
