"""M3 Change 3: upgrade-tenant-rag-async-hybrid-search 单元测试"""

from __future__ import annotations

from unittest.mock import patch

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain_core.documents import Document
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v2 import knowledge as knowledge_api
from app.core.auth import issue_access_token
from app.core.exceptions import register_exception_handlers
from app.db.base import Base
from app.db.models import KnowledgeDocument, Tenant
from app.db.session import get_db_session
from app.services.hybrid_retriever import HybridRetriever
from app.workers.indexing_worker import IndexingWorker


@pytest_asyncio.fixture
async def rag_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session:
        session.add_all(
            [
                Tenant(id="tenant-a", name="Tenant A", slug="tenant-a"),
                Tenant(id="tenant-b", name="Tenant B", slug="tenant-b"),
            ]
        )
        await session.commit()

    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_async_upload_returns_202_failure_marks_failed_and_delete_cleans_vectors(rag_db):
    """异步上传返回 202，索引失败真实落 FAILED 状态，删除文档同步清理向量。"""
    deleted_calls: list[tuple[str, str]] = []

    def failing_add(_chunks):
        raise RuntimeError("DashScope embedding timeout")

    def fake_delete(tenant_id: str, doc_id: str) -> int:
        deleted_calls.append((tenant_id, doc_id))
        return 3

    worker = IndexingWorker(
        session_factory=rag_db,
        add_vectors_fn=failing_add,
        delete_vectors_fn=fake_delete,
    )

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(knowledge_api.router, prefix="/api/v2")

    async def _override():
        async with rag_db() as s:
            yield s

    app.dependency_overrides[get_db_session] = _override
    admin_a = issue_access_token(user_id="adm-a", tenant_id="tenant-a", role="tenant_admin")
    admin_b = issue_access_token(user_id="adm-b", tenant_id="tenant-b", role="tenant_admin")

    with patch.object(knowledge_api, "indexing_worker", worker):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_up = await client.post(
                "/api/v2/knowledge/documents",
                files={"file": ("cpu_sop.md", b"# CPU High\nERR_POOL_EXHAUSTED check thread pool", "text/markdown")},
                data={"service_name": "order-api"},
                headers={"Authorization": f"Bearer {admin_a}"},
            )
            assert r_up.status_code == 202
            doc_id = r_up.json()["id"]

            # 后台任务执行后因 Embedding 超时真实落库 FAILED
            async with rag_db() as s:
                row = (
                    await s.execute(select(KnowledgeDocument).where(KnowledgeDocument.id == doc_id))
                ).scalar_one()
                assert row.status == "FAILED"
                assert "embedding timeout" in (row.error_message or "").lower()

            # 租户 B 不可删除租户 A 文档
            r_cross = await client.delete(
                f"/api/v2/knowledge/documents/{doc_id}",
                headers={"Authorization": f"Bearer {admin_b}"},
            )
            assert r_cross.status_code == 403

            # 租户 A 删除文档同步清理向量
            r_del = await client.delete(
                f"/api/v2/knowledge/documents/{doc_id}",
                headers={"Authorization": f"Bearer {admin_a}"},
            )
            assert r_del.status_code == 200
            assert r_del.json()["deleted_vectors"] == 3
            assert deleted_calls == [("tenant-a", doc_id)]


@pytest.mark.asyncio
async def test_hybrid_retriever_enforces_tenant_isolation_bm25_exact_code_and_threshold():
    """混合检索必须隔离跨租户分片、精准命中错误码，且无关查询被阈值过滤为空。"""
    doc_a_exact = Document(
        page_content="处理指南：出现 ERR_POOL_EXHAUSTED 时需检查 order-api 数据库连接池上限。",
        metadata={"tenant_id": "tenant-a", "document_id": "d1", "_file_name": "db.md"},
    )
    doc_a_generic = Document(
        page_content="常规系统巡检手册：每日查看磁盘与网络监控面板。",
        metadata={"tenant_id": "tenant-a", "document_id": "d2", "_file_name": "ops.md"},
    )
    doc_b_secret = Document(
        page_content="租户 B 机密文档：ERR_POOL_EXHAUSTED 内部处置流程。",
        metadata={"tenant_id": "tenant-b", "document_id": "d3", "_file_name": "b.md"},
    )

    async def fake_dense(tenant_id: str, _query: str, _k: int):
        # 故意混入租户 B 文档，验证服务端强制二次过滤
        return [(doc_b_secret, 0.99), (doc_a_generic, 0.40), (doc_a_exact, 0.35)]

    async def fake_corpus(tenant_id: str):
        return [doc_a_exact, doc_a_generic, doc_b_secret]

    retriever = HybridRetriever(
        dense_search_fn=fake_dense,
        lexical_corpus_fn=fake_corpus,
        min_score_threshold=0.02,
    )

    # 1. 查询精确错误码：BM25 + RRF 将精确匹配文档排在第一位且不包含租户 B 文档
    hits = await retriever.retrieve(tenant_id="tenant-a", query="ERR_POOL_EXHAUSTED", top_k=2)
    assert len(hits) >= 1
    assert all(c.document.metadata["tenant_id"] == "tenant-a" for c in hits)
    assert hits[0].document.metadata["document_id"] == "d1"

    # 2. 完全无关查询且设较高阈值：返回空列表而非强行拼凑噪音
    async def low_dense(_tid: str, _q: str, _k: int):
        return [(doc_a_generic, 0.0)]

    strict_retriever = HybridRetriever(
        dense_search_fn=low_dense,
        lexical_corpus_fn=fake_corpus,
        min_score_threshold=0.05,
    )
    empty_hits = await strict_retriever.retrieve(
        tenant_id="tenant-a", query="完全无关的火星天气预报xyz", top_k=3
    )
    assert empty_hits == []
