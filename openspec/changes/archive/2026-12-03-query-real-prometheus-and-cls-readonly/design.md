# Design

## Context

v1 仅有两个本地 FastMCP Mock 脚本和一个单租户的 `query_prometheus_alerts`；真实生产中不同租户拥有各自独立的 Prometheus 地址、凭证及腾讯云 CLS 子账号/Region/Logset/Topic。

## Goals / Non-Goals

**Goals:**
- 以统一只读接口封装真实 Prometheus Query API 与腾讯云 CLS SDK；
- 保证凭证加密/Secret Manager 读取、日志脱敏、严格超时与禁 Mock 守卫。

**Non-Goals:**
- 不提供任何写操作或变更类 API；
- 不在本 change 内实现 Agent 自主扩查策略（归属 M3 `enforce-tool-gateway-and-agent-budgets`）。

## Decisions

1. **进程内只读 Adapter 优先，MCP 作为可选外挂**：核心 Prometheus 与 CLS 查询直接通过带连接池的异步 Python Adapter 执行（低延迟、强租户凭证隔离），避免多租户密钥在共享 MCP 进程间串联泄露。
2. **CLS SDK 线程池隔离**：腾讯云官方 `tencentcloud-sdk-python-cls` 为同步 SDK，通过 `asyncio.to_thread` 包装并加 `asyncio.wait_for` 超时控制，避免阻塞事件循环。
3. **敏感字段统一脱敏器**：复用共享脱敏模块对日志内容中的手机号、身份证号、密钥、Authorization Header 做正则替换。

## Risks / Trade-offs

- 腾讯云 CLS API 存在 QPS 限流，需在 Adapter 层针对 `RequestLimitExceeded` 实现短退避重试并透出明确 `RATE_LIMITED` 状态。
