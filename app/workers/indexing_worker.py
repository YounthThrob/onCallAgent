"""异步知识库文档索引 Worker（PENDING -> INDEXING -> READY | FAILED）"""

from __future__ import annotations

import asyncio
from typing import Callable, Optional

from langchain_core.documents import Document
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import KnowledgeDocument
from app.db.session import get_session_factory
from app.services.document_splitter_service import document_splitter_service
from app.services.vector_store_manager import vector_store_manager


class IndexingWorker:
    """后台异步分块、注入 tenant_id/document_id 元数据并写入向量存储。"""

    def __init__(
        self,
        session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
        add_vectors_fn: Optional[Callable[[list[Document]], list[str]]] = None,
        delete_vectors_fn: Optional[Callable[[str, str], int]] = None,
    ):
        self.session_factory = session_factory or get_session_factory()
        self._add_vectors_fn = add_vectors_fn or vector_store_manager.add_documents
        self._delete_vectors_fn = delete_vectors_fn

    async def process_document(self, document_id: str) -> str:
        """异步索引单个文档并真实反映 READY 或 FAILED 状态（绝不吞错）。"""
        async with self.session_factory() as session:
            doc = (
                await session.execute(
                    select(KnowledgeDocument).where(KnowledgeDocument.id == document_id)
                )
            ).scalar_one_or_none()
            if doc is None:
                return "NOT_FOUND"

            doc.status = "INDEXING"
            doc.error_message = None
            await session.commit()

            try:
                chunks = document_splitter_service.split_document(doc.content_text, doc.filename)
                for chunk in chunks:
                    chunk.metadata["tenant_id"] = doc.tenant_id
                    chunk.metadata["document_id"] = doc.id
                    chunk.metadata["service_name"] = doc.service_name
                    chunk.metadata["_file_name"] = doc.filename

                if chunks:
                    await asyncio.to_thread(self._add_vectors_fn, chunks)

                doc.chunk_count = len(chunks)
                doc.status = "READY"
                doc.error_message = None
                await session.commit()
                return "READY"
            except Exception as exc:
                doc.status = "FAILED"
                doc.error_message = str(exc)[:500]
                await session.commit()
                return "FAILED"

    async def delete_document_vectors(self, tenant_id: str, document_id: str) -> int:
        """同步清理指定文档在向量库中的全部分片。"""
        if self._delete_vectors_fn is not None:
            return await asyncio.to_thread(self._delete_vectors_fn, tenant_id, document_id)

        def _default_delete() -> int:
            from app.core.milvus_client import milvus_manager

            collection = milvus_manager.get_collection()
            expr = f'metadata["tenant_id"] == "{tenant_id}" and metadata["document_id"] == "{document_id}"'
            res = collection.delete(expr)
            return int(getattr(res, "delete_count", 0))

        return await asyncio.to_thread(_default_delete)


indexing_worker = IndexingWorker()
