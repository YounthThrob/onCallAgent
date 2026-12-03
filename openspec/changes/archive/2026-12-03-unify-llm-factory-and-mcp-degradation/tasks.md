# Tasks

## 1. 统一 LLM 工厂与角色配置

- [x] 1.1 在 `app/config.py` 新增按角色模型与超时配置（`planner_model`、`executor_model`、`reporter_model`、`llm_request_timeout`）
- [x] 1.2 重构 `app/core/llm_factory.py` 提供 `get_model(role, streaming=False)`，替换 `planner.py`、`executor.py`、`replanner.py`、`rag_agent_service.py` 中的散落实例化

## 2. MCP 安全降级缓存与工具异步化

- [x] 2.1 在 `app/agent/mcp_client.py` 新增 `get_cached_mcp_tools_safe(ttl_seconds=60)`，并在 AIOps 三节点中统一替换直接 `get_tools()` 调用
- [x] 2.2 将 `app/tools/query_metrics_alerts.py` 改为异步 `httpx.AsyncClient` 实现
- [x] 2.3 删除未被引用的 `app/services/vector_search_service.py` 并清理相关导入

## 3. 自动化验证

- [x] 3.1 编写单元测试验证按角色模型路由、MCP 不可达时降级不抛异常、缓存命中减少重复调用及异步 Prometheus 查询行为
