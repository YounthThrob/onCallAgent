# tool-gateway-and-budgets Specification

## Purpose
通过独立于 Agent 的 Tool Gateway 与 Budget Guard 对受限诊断 Agent 实施强权限边界、只读工具约束、审计留痕与多维成本/耗时熔断降级。

## Requirements

### Requirement: Tool Gateway 强制只读与租户/Topic 权限边界
`ToolGateway` MUST authorize every tool call independently of the LLM, allowing only read-only allowlisted tools scoped to the run's `tenant_id` and authorized `ServiceMapping`, and MUST persist every allowed or denied attempt in `tool_invocations`.

#### Scenario: Agent 尝试查询未授权的 CLS Topic 或跨租户数据
- **WHEN** 受限 Agent 生成的工具调用参数指向非当前服务映射的 `cls_topic_id` 或包含写操作指令
- **THEN** `ToolGateway` 立即拒绝执行，在 `tool_invocations` 记录 `DENIED` 与拦截原因，并向 Agent 返回结构化拒绝说明

### Requirement: 多维预算上限与过载降级
`BudgetGuard` MUST enforce `max_agent_steps`, `max_tool_calls`, `max_duration_seconds`, and tenant daily token soft/hard limits; reaching a hard limit MUST stop further Agent expansion and transition the run to `DEGRADED` report generation using already-collected evidence.

#### Scenario: 诊断过程中触发单次工具调用或 Token 硬上限
- **WHEN** 受限 Agent 累计工具调用达到 15 次或租户当日 Token 达到硬限制
- **THEN** Workflow 立即终止后续扩展查询，保留已收集的真实 `Evidence`，进入降级报告生成并标记运行状态为 `DEGRADED`

#### Scenario: 租户触发每日模型软限制
- **WHEN** 租户当日 Token 消耗越过软限制阈值但未达硬限制
- **THEN** 系统继续完成当前诊断，同时向管理员发出配额预警通知（同一周期内幂等不刷屏）
