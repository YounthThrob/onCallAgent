# Design

## Context

目前项目里 `llm_factory.py` 使用 `ChatOpenAI`，而业务代码全部直接实例化 `ChatQwen`；且每次节点执行都调用 `mcp_client.get_tools()` 触发重复网络开销，且未做安全降级。

## Goals / Non-Goals

**Goals:**
- 收敛所有 LLM 实例创建到单一工厂；
- 消除重复 MCP 工具发现握手并统一降级；
- 将核心本地告警工具升级为异步 I/O 并清理无用服务文件。

**Non-Goals:**
- 不在本 change 内实现 Token 预算配额持久化统计（归属 M3 `enforce-tool-gateway-and-agent-budgets`）。

## Decisions

1. **工厂支持 `ChatQwen` / OpenAI 兼容双后端**：在 `LLMFactory` 内部统一封装 `ChatQwen`（默认）并保留配置化 `base_url` 与 `request_timeout`/`max_retries`。
2. **MCP 工具 TTL 缓存**：在 `mcp_client.py` 中维护带时间戳的缓存（默认 60s）与 `asyncio.Lock` 防止并发惊群；加载失败时返回空列表 + 错误摘要供上层记入降级状态。
3. **移除死代码**：确认无引用后删除 `app/services/vector_search_service.py`，减少维护负担。

## Risks / Trade-offs

- MCP 工具列表缓存 60 秒意味着 MCP Server 动态新增工具后最多延迟 60 秒生效，可通过提供显式刷新方法规避。
