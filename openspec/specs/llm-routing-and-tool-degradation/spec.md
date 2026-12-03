# llm-routing-and-tool-degradation Specification

## Purpose
统一全项目的大模型创建、按角色路由、请求超时与外部 MCP 工具降级机制，消除每次步骤重复握手和单点工具故障导致的流程崩溃。

## Requirements

### Requirement: 统一 LLM 工厂与按角色模型路由
All agent nodes and chat services MUST obtain LLM instances through `LLMFactory`, supporting distinct model names, temperatures, and request timeouts per role (`planner`, `executor`, `reporter`, `chat`).

#### Scenario: 配置不同角色模型并创建客户端
- **WHEN** 配置 `PLANNER_MODEL=qwen-max`、`EXECUTOR_MODEL=qwen-plus` 与 `LLM_REQUEST_TIMEOUT=30`
- **THEN** `LLMFactory.get_model(role="planner")` 与 `get_model(role="executor")` 分别返回对应模型且均应用 30 秒超时配置

### Requirement: MCP 工具加载统一安全降级与缓存
Planner, Executor, and Replanner MUST load MCP tools through a unified safe loader with TTL caching so that a single unreachable MCP server degrades gracefully without crashing the diagnosis run.

#### Scenario: 某个 MCP 服务宕机时执行诊断
- **WHEN** `monitor` MCP 服务不可达而本地工具正常时执行 Planner 与 Executor
- **THEN** 系统记录降级告警，使用本地可用工具继续完成诊断，不抛出未捕获异常

### Requirement: Prometheus 告警查询工具全异步非阻塞
`query_prometheus_alerts` MUST use asynchronous HTTP I/O (`httpx.AsyncClient`) so concurrent tool invocations do not block the FastAPI event loop.

#### Scenario: 并发调用告警查询与健康检查
- **WHEN** 多个异步诊断任务同时调用 `query_prometheus_alerts` 且 Prometheus 响应耗时 3 秒
- **THEN** 事件循环不被阻塞，其他 HTTP 请求仍可正常响应
