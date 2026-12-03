# Proposal

## Why

**知识库管理员**可以**异步上传、更新和删除租户隔离的运维文档并通过混合检索与重排精准召回相关 SOP**，从而**避免上传阻塞主服务、防止自动删库并显著提升排障知识命中率**。

当前 v1 RAG 子系统存在四处生产级短板（对应 PRD-v2.0 §14.3 与里程碑 M3）：
1. `POST /api/upload` 在 HTTP 请求内同步执行分块、Embedding 与 Milvus 写入，阻塞事件循环，且吞掉索引失败异常返回 HTTP 200；
2. 所有文档混存在单一 `biz` collection，无 `tenant_id` 隔离，无文档列表与删除同步清向量能力；
3. 仅做纯 L2 稠密向量检索（无关键词/BM25 混合检索、无 Rerank、无最低相似度阈值），对错误码、服务名等运维专有词召回差。

## What Changes

- 新增 PostgreSQL `knowledge_documents` 表记录文档元信息（`tenant_id`、`filename`、`content_hash`、`service_name`、`status: PENDING|INDEXING|READY|FAILED`、`error_message`）；
- 将文档上传改造为异步索引流：`POST /api/v2/knowledge/documents` 落盘/存元数据后投递 RabbitMQ 索引任务立即返回 `202 Accepted`，由后台 Worker 异步执行分块与向量化并更新状态；支持内容哈希幂等去重、列表查询与 `DELETE /api/v2/knowledge/documents/{id}` 同步删除 Milvus 对应分片；
- 在 Milvus 元数据与检索表达式中强制注入 `tenant_id` 过滤（防止跨租户召回）；
- 升级检索管道为 **Hybrid Search（BM25/稀疏词法 + 稠密向量 RRF 融合）+ 可配置 Reranker + 最低相关性阈值过滤**，未达阈值返回空结果而非噪音。

## Capabilities

### New Capabilities
- `tenant-rag-knowledge-base`: 租户隔离的知识库文档全生命周期异步索引、同步删向量及运维场景 Hybrid Search + Rerank 检索。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/api/v2/knowledge.py`、`app/workers/indexing_worker.py`、`app/services/hybrid_retriever.py`
- 影响文件：`app/services/vector_store_manager.py`、`app/services/vector_index_service.py`、`app/tools/knowledge_tool.py`、`app/db/models.py`
- 里程碑：M3（生产级 RAG 治理）
