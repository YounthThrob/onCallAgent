"""生产级租户隔离 Hybrid Retriever（Dense 向量 + BM25 词法 RRF 融合 + Reranker + 最低相关性阈值）"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional, Sequence

from langchain_core.documents import Document

_TOKEN_RE = re.compile(r"[A-Za-z0-9_\-\.]+|[\u4e00-\u9fff]")


def tokenize_ops_text(text: str) -> list[str]:
    """面向运维文本（错误码、指标名、英文标识与中文词）的分词器。"""
    return [tok.lower() for tok in _TOKEN_RE.findall(text or "")]


def compute_bm25_scores(query: str, docs: Sequence[Document], k1: float = 1.5, b: float = 0.75) -> list[float]:
    """轻量 BM25 词法打分，专门补强错误码/服务名等精确字面词匹配。"""
    if not docs:
        return []
    q_terms = tokenize_ops_text(query)
    if not q_terms:
        return [0.0 for _ in docs]

    tokenized_docs = [tokenize_ops_text(d.page_content) for d in docs]
    n_docs = len(tokenized_docs)
    avgdl = sum(len(t) for t in tokenized_docs) / max(n_docs, 1)

    df: dict[str, int] = {}
    for terms in tokenized_docs:
        for t in set(terms):
            df[t] = df.get(t, 0) + 1

    scores: list[float] = []
    for terms in tokenized_docs:
        dl = len(terms)
        tf: dict[str, int] = {}
        for t in terms:
            tf[t] = tf.get(t, 0) + 1
        score = 0.0
        for qt in q_terms:
            freq = tf.get(qt, 0)
            if freq == 0:
                continue
            doc_freq = df.get(qt, 0)
            idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
            denom = freq + k1 * (1.0 - b + b * dl / max(avgdl, 1.0))
            score += idf * (freq * (k1 + 1.0) / max(denom, 1e-9))
        scores.append(score)
    return scores


@dataclass
class RetrievedChunk:
    document: Document
    score: float
    dense_rank: Optional[int] = None
    bm25_rank: Optional[int] = None


class HybridRetriever:
    """强制租户隔离的混合检索器（Dense + BM25 RRF + 可选 Reranker + 最低相关性阈值）"""

    def __init__(
        self,
        *,
        dense_search_fn: Optional[Callable[[str, str, int], Awaitable[list[tuple[Document, float]]]]] = None,
        lexical_corpus_fn: Optional[Callable[[str], Awaitable[list[Document]]]] = None,
        rerank_fn: Optional[Callable[[str, list[Document]], Awaitable[list[tuple[Document, float]]]]] = None,
        rrf_k: int = 60,
        min_score_threshold: float = 0.015,
    ):
        self._dense_search_fn = dense_search_fn
        self._lexical_corpus_fn = lexical_corpus_fn
        self._rerank_fn = rerank_fn
        self.rrf_k = rrf_k
        self.min_score_threshold = min_score_threshold

    async def _default_dense_search(
        self, tenant_id: str, query: str, top_k: int
    ) -> list[tuple[Document, float]]:
        import asyncio
        from app.services.vector_store_manager import vector_store_manager

        def _sync_search() -> list[tuple[Document, float]]:
            vs = vector_store_manager.get_vector_store()
            expr = f'metadata["tenant_id"] == "{tenant_id}"' if tenant_id else None
            kwargs: dict[str, Any] = {"k": top_k}
            if expr:
                kwargs["expr"] = expr
            return vs.similarity_search_with_score(query, **kwargs)

        return await asyncio.to_thread(_sync_search)

    async def retrieve(
        self,
        *,
        tenant_id: str,
        query: str,
        top_k: int = 3,
        min_threshold: Optional[float] = None,
    ) -> list[RetrievedChunk]:
        """执行服务端强制 tenant_id 隔离的混合检索并按相关性阈值兜底。"""
        if not tenant_id or not query.strip():
            return []

        threshold = min_threshold if min_threshold is not None else self.min_score_threshold
        candidate_k = max(top_k * 3, 10)

        dense_fn = self._dense_search_fn or self._default_dense_search
        dense_hits = await dense_fn(tenant_id, query, candidate_k)

        # 二次防线：无论底层向量库是否支持 expr，服务端强制剔除非本租户分片
        dense_filtered = [
            (doc, score)
            for doc, score in dense_hits
            if str(doc.metadata.get("tenant_id", "")) == tenant_id
        ]

        # 获取同租户词法候选（若未注入外部语料库则使用 dense 召回集）
        if self._lexical_corpus_fn is not None:
            raw_corpus = await self._lexical_corpus_fn(tenant_id)
            lexical_docs = [d for d in raw_corpus if str(d.metadata.get("tenant_id", "")) == tenant_id]
        else:
            lexical_docs = [d for d, _ in dense_filtered]

        # 1. BM25 词法排序
        bm25_scores = compute_bm25_scores(query, lexical_docs)
        bm25_ranked = [
            (doc, s)
            for doc, s in sorted(zip(lexical_docs, bm25_scores), key=lambda x: x[1], reverse=True)
            if s > 0.0
        ][:candidate_k]

        # 2. RRF 融合打分（用 content + document_id 作为去重键）
        fused: dict[str, RetrievedChunk] = {}

        def _doc_key(d: Document) -> str:
            return f"{d.metadata.get('document_id', '')}:{hash(d.page_content)}"

        for rank, (doc, dense_sim) in enumerate(dense_filtered, start=1):
            # 仅当 dense 相似度有效（> 0）才计入 RRF
            if dense_sim <= 0.0:
                continue
            key = _doc_key(doc)
            rrf_add = 1.0 / (self.rrf_k + rank)
            if key not in fused:
                fused[key] = RetrievedChunk(document=doc, score=rrf_add, dense_rank=rank)
            else:
                fused[key].score += rrf_add
                fused[key].dense_rank = rank

        for rank, (doc, _bm25_s) in enumerate(bm25_ranked, start=1):
            key = _doc_key(doc)
            rrf_add = 1.0 / (self.rrf_k + rank)
            if key not in fused:
                fused[key] = RetrievedChunk(document=doc, score=rrf_add, bm25_rank=rank)
            else:
                fused[key].score += rrf_add
                fused[key].bm25_rank = rank

        ranked_chunks = sorted(fused.values(), key=lambda c: c.score, reverse=True)

        # 3. 可选 Reranker 重排
        if self._rerank_fn is not None and ranked_chunks:
            reranked = await self._rerank_fn(query, [c.document for c in ranked_chunks[:candidate_k]])
            ranked_chunks = [
                RetrievedChunk(document=doc, score=float(score))
                for doc, score in sorted(reranked, key=lambda x: x[1], reverse=True)
                if str(doc.metadata.get("tenant_id", "")) == tenant_id
            ]

        # 4. 最低相关性阈值过滤（不达标返回空列表而非强行拼凑噪音）
        return [c for c in ranked_chunks if c.score >= threshold][:top_k]


hybrid_retriever = HybridRetriever()
