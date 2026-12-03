# Design

## Context

当前 `vector_store_manager.py` 第 153 行和 `vector_embedding_service.py` 第 125 行在模块级直接实例化，触发了早于 FastAPI `lifespan` 的 Milvus 连接与 Monkey Patch，导致任何单测或未来 `alert-gateway` 独立进程无法隔离导入。

## Goals / Non-Goals

**Goals:**
- 所有外部客户端（Milvus、Embeddings、VectorStore）改为懒初始化（首次调用 `get_*()` 时按需初始化）；
- 实现真实探活的 `/health/live` 与 `/health/ready`。

**Non-Goals:**
- 不在本 change 内拆分多进程入口（将在 M1 接入 PostgreSQL/RabbitMQ 时按需拆分部署入口）。

## Decisions

1. **懒初始化 + 线程/协程安全锁**：`VectorStoreManager.get_vector_store()` 和 `DashScopeEmbeddings` 延迟到实际调用时构造底层客户端；提供 `get_embedding_service()` 工厂函数并保留兼容代理对象。
2. **真实探活实现**：`milvus_manager.health_check()` 改为调用 `utility.has_collection(self.COLLECTION_NAME, timeout=2.0)`（或 `self._client.list_collections()`），捕获异常返回 `False`。
3. **探针分层**：`/health/live` 零外部依赖恒返 200；`/health/ready` 汇总各组件状态，Milvus 不可用时对全量模式返回 503 并给出每个依赖的详细状态。

## Risks / Trade-offs

- 懒初始化意味着首次 RAG 查询会承担一次性的连接建立耗时（可在 `lifespan` 中做非阻塞预热尝试并捕获失败）。
