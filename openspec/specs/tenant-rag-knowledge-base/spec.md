# tenant-rag-knowledge-base Specification

## Purpose
将知识库升级为支持多租户隔离、异步文档索引状态机、删除同步清理向量以及面向运维专有名词的混合检索与重排的生产级 RAG 子系统。

## Requirements

### Requirement: 文档上传异步索引与状态可观测
Uploading a knowledge document MUST persist metadata with status `PENDING`, enqueue an asynchronous indexing job, and return HTTP `202` immediately without blocking on embedding calls; indexing failures MUST transition the document to `FAILED` with an actionable error message.

#### Scenario: 上传文档时 Embedding API 超时
- **WHEN** 管理员上传运维 SOP 文档后后台索引 Worker 调用 DashScope Embedding 失败
- **THEN** 文档状态更新为 `FAILED` 并记录错误摘要，不会向用户谎报索引成功

### Requirement: 文档删除同步清理向量分片与租户隔离检索
Deleting a document MUST remove all associated vector chunks in Milvus, and every retrieval query MUST enforce a server-side `tenant_id` filter expression so documents from other tenants are never recalled.

#### Scenario: 租户 A 检索知识库且租户 B 存在高度相似文档
- **WHEN** 租户 A 的诊断任务或对话助手执行知识检索
- **THEN** 检索表达式强制过滤 `tenant_id == tenant_a`，绝不返回租户 B 的任何分片

### Requirement: 运维场景混合检索、重排与相关性阈值兜底
The knowledge retriever MUST combine dense vector search with keyword/BM25 matching (hybrid fusion), apply reranking when enabled, and discard chunks scoring below the configured relevance threshold.

#### Scenario: 查询精确错误码或完全无关内容
- **WHEN** 检索查询包含精确错误码 `ERR_POOL_EXHAUSTED` 时，混合检索将其排入 Top-K；当查询与知识库完全无关且所有候选低于阈值时
- **THEN** 错误码精确命中对应 SOP；无关查询返回空列表而不强行拼接低质噪音文档
