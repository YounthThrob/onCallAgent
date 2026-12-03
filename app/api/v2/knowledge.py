"""v2 知识库文档管理接口（异步上传 202、状态查询、删除同步清向量、强制租户隔离）"""

from __future__ import annotations

import hashlib
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, require_role
from app.core.exceptions import AppError, get_request_id
from app.db.models import KnowledgeDocument
from app.db.repositories import TenantScopedRepository
from app.db.session import get_db_session
from app.services.audit_service import audit_service
from app.workers.indexing_worker import indexing_worker

router = APIRouter()
_doc_repo = TenantScopedRepository(KnowledgeDocument)
ALLOWED_EXTENSIONS = ("md", "txt")
MAX_DOC_BYTES = 10 * 1024 * 1024


class KnowledgeDocumentOut(BaseModel):
    id: str
    tenant_id: str
    filename: str
    service_name: str
    content_hash: str
    chunk_count: int
    status: str
    error_message: Optional[str]


def _to_out(d: KnowledgeDocument) -> KnowledgeDocumentOut:
    return KnowledgeDocumentOut(
        id=d.id,
        tenant_id=d.tenant_id,
        filename=d.filename,
        service_name=d.service_name,
        content_hash=d.content_hash,
        chunk_count=d.chunk_count,
        status=d.status,
        error_message=d.error_message,
    )


@router.get("/knowledge/documents", response_model=list[KnowledgeDocumentOut])
async def list_knowledge_documents(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[KnowledgeDocumentOut]:
    rows = list(
        (
            await session.execute(
                select(KnowledgeDocument)
                .where(KnowledgeDocument.tenant_id == principal.tenant_id)
                .order_by(KnowledgeDocument.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [_to_out(r) for r in rows]


@router.post("/knowledge/documents", response_model=KnowledgeDocumentOut, status_code=202)
async def upload_knowledge_document(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    service_name: str = Form(default=""),
    principal: Principal = Depends(require_role("platform_admin", "tenant_admin")),
    session: AsyncSession = Depends(get_db_session),
) -> KnowledgeDocumentOut:
    """异步上传文档：写元数据（PENDING）+ 投递后台索引任务后立即返回 202 Accepted。"""
    filename = (file.filename or "").strip()
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if not filename or ext not in ALLOWED_EXTENSIONS:
        raise AppError(
            status_code=400,
            code="UNSUPPORTED_DOCUMENT_TYPE",
            message=f"仅支持上传 {', '.join(ALLOWED_EXTENSIONS)} 格式文档",
        )

    raw = await file.read()
    if len(raw) > MAX_DOC_BYTES:
        raise AppError(status_code=413, code="DOCUMENT_TOO_LARGE", message="文档大小超过 10MB 上限")

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError(status_code=400, code="INVALID_ENCODING", message="仅支持 UTF-8 文本编码") from exc

    content_hash = hashlib.sha256(raw).hexdigest()

    # 幂等去重：同租户同文件名同哈希直接返回已有记录，避免重复向量化
    existing = (
        await session.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.tenant_id == principal.tenant_id,
                KnowledgeDocument.filename == filename,
                KnowledgeDocument.content_hash == content_hash,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return _to_out(existing)

    doc = KnowledgeDocument(
        tenant_id=principal.tenant_id,
        filename=filename,
        service_name=service_name.strip(),
        content_hash=content_hash,
        content_text=text,
        status="PENDING",
    )
    session.add(doc)
    await session.flush()
    await audit_service.record(
        session,
        principal=principal,
        action="knowledge_document.upload",
        resource_type="knowledge_document",
        resource_id=doc.id,
        outcome="ALLOWED",
        request_id=get_request_id(request),
        details={"filename": filename, "content_hash": content_hash},
    )

    background_tasks.add_task(indexing_worker.process_document, doc.id)
    return _to_out(doc)


@router.delete("/knowledge/documents/{document_id}")
async def delete_knowledge_document(
    document_id: str,
    request: Request,
    principal: Principal = Depends(require_role("platform_admin", "tenant_admin")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """删除本租户知识库文档并同步清理 Milvus 中对应向量分片。"""
    doc = await _doc_repo.get_by_id(session, principal.tenant_id, document_id)
    if doc is None:
        if await _doc_repo.exists_in_other_tenant(session, principal.tenant_id, document_id):
            await audit_service.record(
                session,
                principal=principal,
                action="knowledge_document.delete",
                resource_type="knowledge_document",
                resource_id=document_id,
                outcome="DENIED",
                request_id=get_request_id(request),
                details={"reason": "cross_tenant_access_blocked"},
            )
            raise AppError(status_code=403, code="CROSS_TENANT_FORBIDDEN", message="无权删除其他租户文档")
        raise AppError(status_code=404, code="DOCUMENT_NOT_FOUND", message=f"未找到文档: {document_id}")

    deleted_vectors = await indexing_worker.delete_document_vectors(principal.tenant_id, doc.id)
    await session.delete(doc)
    await audit_service.record(
        session,
        principal=principal,
        action="knowledge_document.delete",
        resource_type="knowledge_document",
        resource_id=document_id,
        outcome="ALLOWED",
        request_id=get_request_id(request),
        details={"deleted_vectors": deleted_vectors},
    )
    return {"deleted": True, "document_id": document_id, "deleted_vectors": deleted_vectors}
