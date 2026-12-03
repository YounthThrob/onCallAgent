# Proposal

## Why

**系统架构师**可以**通过统一 LLM 工厂按角色路由模型并在任意 MCP 故障时平滑降级**，从而**降低单次诊断延迟与成本并避免单点工具故障中断排查**。

当前代码存在明显的资源初始化碎片化与降级不一致问题（对应 PRD-v2.0 §12.4 与里程碑 M0）：
1. `app/core/llm_factory.py` 已定义但全项目无一处调用，Planner/Executor/Replanner 每次执行都各自重复实例化 `ChatQwen` 并混用 `config.rag_model`；
2. `planner.py`、`executor.py`、`replanner.py` 每步都重新调用 `await mcp_client.get_tools()`，且未复用 `load_mcp_tools_safe`，任一 MCP 宕机即导致整个诊断退化或崩溃；
3. 本地工具 `query_prometheus_alerts` 与 `retrieve_knowledge` 为同步阻塞实现，并发时会卡死 FastAPI 事件循环；同时 `vector_search_service.py` 成为未被引用的死代码。

## What Changes

- 统一改造 `app/core/llm_factory.py`，支持按角色（`planner` / `executor` / `reporter` / `chat`）获取带统一超时（`request_timeout`）和重试参数的模型实例，并替换各节点中散落的 `ChatQwen` 初始化；
- 在 `app/agent/mcp_client.py` 增加带 TTL 缓存的 `get_cached_mcp_tools_safe()`，在 Planner/Executor/Replanner 中统一走安全降级（MCP 不可用时仅用本地工具并记录降级标记）；
- 将 `app/tools/query_metrics_alerts.py` 改造为异步 `httpx.AsyncClient`，清理未使用的 `vector_search_service.py` 冗余代码。

## Capabilities

### New Capabilities
- `llm-routing-and-tool-degradation`: 按角色路由的统一 LLM 工厂、带缓存的 MCP 安全降级加载与全异步本地工具调用。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 影响文件：`app/core/llm_factory.py`、`app/config.py`、`app/agent/mcp_client.py`、`app/agent/aiops/{planner,executor,replanner}.py`、`app/services/rag_agent_service.py`、`app/tools/query_metrics_alerts.py`、`app/services/vector_search_service.py`
- 里程碑：M0（工程治理与稳定性）
