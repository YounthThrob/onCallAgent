# Design

## Context

PRD-v2.0 §5.1 明确“Tool Gateway 决定工具是否允许调用，Agent 不拥有最终权限”；§16 要求即使业务预算未定也必须实施技术上限与降级策略。

## Goals / Non-Goals

**Goals:**
- 将权限判断与审计完全下沉到确定性 Python 代码 `ToolGateway`；
- 在 LangGraph / Workflow 层用 `BudgetGuard` 精确计数步数、工具次数、耗时与 Token；
- 触达上限时优雅降级而非直接报错丢弃已采集证据。

**Non-Goals:**
- 不实现自动处置工具或写操作审批流（PRD §4 明确非目标）。

## Decisions

1. **代理封装工具**：提供给受限 Agent 的工具全部通过 `ToolGateway.wrap_tool(tool, run_context)` 包装，隐式绑定 `tenant_id` 与允许的 `topic_id`/`selectors`，LLM 即使尝试篡改参数也会在校验层被拦截。
2. **Token 统计来源**：从 LLM 响应的 `usage_metadata`（`input_tokens`/`output_tokens`）实时累加写入 `DiagnosisRun` 与租户日用量计数器。
3. **无死循环硬兜底**：除 `BudgetGuard` 主动检查外，底层图执行同时设置 `recursion_limit` 双重保险。

## Risks / Trade-offs

- 部分模型流式或异常中断时可能不返回精确 `usage_metadata`，此时使用字符长度估算兜底并标记 `estimated=True`。
