# Proposal

## Why

**平台运维工程师**可以**在 Milvus 或大模型不可用时独立启动主服务并通过 `/health/live` 与 `/health/ready` 探针获取真实依赖状态**，从而**防止非核心组件故障拖垮告警入口并准确识别依赖异常**。

当前 v1 代码存在严重的启动耦合与假探活问题（对应 PRD-v2.0 §5.2、§17.2 与里程碑 M0）：
1. `vector_store_manager.py` 和 `vector_embedding_service.py` 在模块导入时即连接 Milvus 和强校验 API Key，任意非核心依赖故障会导致整个 FastAPI 进程无法启动；
2. `milvus_client.py` 的 `health_check()` 仅调用 `connections.list_connections()`（本地内存注册表），Milvus 宕机后仍返回 200；
3. 健康检查路由与文档路径不一致（`/health` vs `/api/health`），且未区分存活探针与就绪探针。

## What Changes

- 将 `VectorStoreManager`、`DashScopeEmbeddings` 和 `MilvusClientManager` 改为显式懒加载/依赖注入初始化，消除 `import` 阶段的网络连接与异常阻断；
- 移除 `app/main.py` `lifespan` 中 Milvus 连接失败即阻断启动的硬依赖，改为降级启动并记录明确告警；
- 在 `app/api/health.py` 提供标准的 `GET /health/live`（仅进程存活）和 `GET /health/ready`（真实网络探活 Milvus 及可选依赖），并保留 `/api/health` 兼容重定向或别名。

## Capabilities

### New Capabilities
- `service-lifecycle-probes`: 应用无副作用启动、非核心依赖懒加载降级以及真实网络连通性的存活/就绪探针。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 影响文件：`app/core/milvus_client.py`、`app/services/vector_store_manager.py`、`app/services/vector_embedding_service.py`、`app/main.py`、`app/api/health.py`
- 里程碑：M0（工程解耦）
