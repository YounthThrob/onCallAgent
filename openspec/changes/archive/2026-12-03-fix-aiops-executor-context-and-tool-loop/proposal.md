# Proposal

## Why

**值班工程师**可以**让诊断执行器继承前序排查结论并在单步内完成多轮工具调用**，从而**消除排查上下文断裂与工具结果静默丢失问题**。

当前 v1 AIOps 编排（`app/agent/aiops/`）存在四处关键业务逻辑 Bug（对应 PRD-v2.0 §12.4 与里程碑 M0）：
1. `executor.py` 只把当前单句 `task` 发给 LLM，完全不传 `past_steps` 与原始告警目标，导致步骤间“失忆”；
2. `executor.py` 硬编码只跑一轮 `llm -> ToolNode -> llm`，若第二轮仍返回 `tool_calls` 则直接返回空字符串；
3. `replanner.py` 将每步结果硬截断为 `result[:300]`，丢失关键报错堆栈；
4. `planner.py` 在未知告警前就拿通用模板做盲 RAG 检索；且 `aiops_service.py` 中 `should_continue` 在 `plan` 与 `response` 同时为空时直接返回 `END` 导致无报告输出。

## What Changes

- 扩展 `PlanExecuteState` 携带结构化执行摘要与步骤预算计数，向 `executor` 注入原始目标与前序 `past_steps` 关键结论；
- 将 `executor` 改造为带最大轮次限制（如 `MAX_TOOL_ROUNDS=4`）的多轮工具调用循环，直到 LLM 输出最终文本或触达上限并生成降级说明；
- 消除 `replanner` 中 `[:300]` 粗暴截断，改为结构化步骤摘要（保留状态、工具名、关键错误与截断标记）；
- 移除 `planner` 在未知告警前的盲 RAG 检索，改为仅当输入包含明确告警/故障特征时按需检索；修复 `aiops_service.py` 空计划无响应提前退出的边界分支。

## Capabilities

### New Capabilities
- `aiops-execution-loop`: AIOps 诊断步骤的上下文继承、有界多轮工具调用循环、无损评估摘要与按需知识检索。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 影响文件：`app/agent/aiops/state.py`、`app/agent/aiops/planner.py`、`app/agent/aiops/executor.py`、`app/agent/aiops/replanner.py`、`app/services/aiops_service.py`
- 里程碑：M0（v1 核心缺陷修复）
