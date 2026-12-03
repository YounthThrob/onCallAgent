# Proposal

## Why

**平台管理员**可以**通过 Tool Gateway 限制受限 Agent 的只读工具范围、步数、时长与 Token 预算**，从而**防止越权查询与死循环并确保超限时平滑输出降级报告**。

在确定性基础采集之后，需要引入受限 Diagnosis Agent 进行假设提出与补充查询（对应 PRD-v2.0 §5.1、§12.3、§16 与里程碑 M3）。但 Agent 绝不能直接拥有数据源最终权限或无限制调用模型，必须由 `ToolGateway` 统一执行租户/Topic 权限判定、只读白名单校验、每次调用落库 `tool_invocations`，并由预算控制器强制执行步骤数、工具数、时间与 Token 软/硬上限。

## What Changes

- 新增 `tool_invocations` 表，完整审计每次工具调用的 `tenant_id`、`run_id`、工具名、脱敏参数、耗时、是否被策略拦截及结果状态；
- 实现 `ToolGateway`：校验工具只读白名单、校验 `tenant_id` 与授权 `cls_topic_id`/选择器边界、拒绝任何写操作或跨租户参数；
- 实现受限 `DiagnosisAgent`（仅在基础采集后按需提出假设并经 `ToolGateway` 发起补充查询与按需知识库检索）；
- 实现 `BudgetGuard`：强制校验 `max_agent_steps=8`、`max_tool_calls=15`、`max_duration_seconds=300` 及租户模型每日软/硬 Token 上限——触达软上限通知管理员，触达硬上限停止 Agent 扩展查询并流转至降级报告生成。

## Capabilities

### New Capabilities
- `tool-gateway-and-budgets`: 受限诊断 Agent 的只读 Tool Gateway 权限拦截、全量工具审计与步骤/工具/时长/Token 预算熔断降级。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/agent/tool_gateway.py`、`app/agent/budget_guard.py`、`app/agent/diagnosis_agent.py`
- 影响文件：`app/db/models.py`、`app/workflows/diagnosis_workflow.py`
- 里程碑：M3（Hybrid Agent 与证据）
