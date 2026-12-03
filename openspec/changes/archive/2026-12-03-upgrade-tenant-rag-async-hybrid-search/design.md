# Design

## Context

v1 `file.py` 同步索引且吞错，Milvus 单表无租户隔离，且 L2 裸检索在运维报错码场景召回不稳定。

## Goals / Non-Goals

**Goals:**
- 文档上传、状态追踪、哈希去重、删除同步清向量闭环；
- 强制租户过滤与 Hybrid Search（稠密 + 稀疏/关键词）+ Rerank + 阈值过滤。

**Non-Goals:**
- 不实现复杂多模态 PDF/OCR 解析（首期继续聚焦 `.md`/`.txt` 运维文档，后续按需扩展）。

## Decisions

1. **Milvus Partition / 标量 `tenant_id` 字段隔离**：在新版 Collection Schema 中将 `tenant_id` 和 `document_id` 提升为顶层标量字段（建倒排索引），替代拼接 JSON 路径字符串 `metadata["_source"] == "..."`，消除表达式注入风险并提升删除/过滤性能。
2. **混合检索实现**：优先采用 Milvus 2.4+ 原生 BM25/Sparse + Dense Hybrid Search（RRF 融合），在不支持稀疏字段的降级环境中回退为 PostgreSQL 全文检索 + Milvus Dense 内存 RRF 融合；重排接入 DashScope `gte-rerank`（可配置开关与超时降级）。
3. **幂等更新**：基于 `(tenant_id, filename, content_hash)` 判定重复上传，内容未变化直接跳过重复向量化。

## Risks / Trade-offs

- 从 v1 无 `tenant_id` 标量字段的 `biz` collection 升级需提供显式离线迁移脚本（严禁启动期自动 `drop_collection`）。
