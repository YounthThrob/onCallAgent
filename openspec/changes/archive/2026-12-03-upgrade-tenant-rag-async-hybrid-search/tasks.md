# Tasks

## 1. 文档生命周期管理与异步索引

- [x] 1.1 在 `app/db/models.py` 新增 `KnowledgeDocument` ORM 模型与迁移脚本
- [x] 1.2 实现 `app/workers/indexing_worker.py` 消费 RabbitMQ 索引任务、更新状态机（`INDEXING`/`READY`/`FAILED`）并写入带 `tenant_id`/`document_id` 标量字段的向量
- [x] 1.3 实现 `app/api/v2/knowledge.py`（`POST` 异步上传、`GET` 列表/状态、`DELETE` 同步删除数据库记录与 Milvus 向量）

## 2. 混合检索、重排与租户隔离工具

- [x] 2.1 实现 `app/services/hybrid_retriever.py`（强制 `tenant_id` 过滤、Dense + BM25 RRF 融合、可配置 Reranker 与最低阈值过滤）
- [x] 2.2 更新 `app/tools/knowledge_tool.py` 改为全异步并接入 `HybridRetriever`
- [x] 2.3 编写显式 Milvus Schema 迁移脚本 `scripts/migrate_milvus_v2.py`

## 3. 自动化验证

- [x] 3.1 编写测试验证异步上传返回 202、索引失败落 `FAILED` 状态、删除文档同步清向量、跨租户零召回以及低相关性阈值过滤生效
