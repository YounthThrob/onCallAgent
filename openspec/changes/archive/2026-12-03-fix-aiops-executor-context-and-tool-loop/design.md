# Design

## Context

`app/agent/aiops/executor.py` 目前把每步当作孤立单轮请求处理，导致真实链式排查几乎必败；`replanner.py` 的 `result[:300]` 会截断绝大多数 JSON 指标与日志。

## Goals / Non-Goals

**Goals:**
- 修复上下文传递、多轮工具循环、摘要保留与空报告边界；
- 为 M2/M3 升级为确定性 Workflow + 受限 Agent 奠定清晰的状态结构。

**Non-Goals:**
- 不在本 change 内接入真实 Prometheus/CLS 或数据库持久化（分别归属 M1/M2）。

## Decisions

1. **Executor 有界 ReAct 循环**：在 `executor()` 中使用 `for round_idx in range(MAX_TOOL_ROUNDS)` 循环执行 `llm_with_tools.ainvoke -> ToolNode`，若到达上限则额外调用一次不绑定工具的总结生成，确保输出永不为静默空串。
2. **上下文注入格式**：将 `input` 摘要 + 最近 `past_steps`（保留每个步骤最多 1500 字符及显式截断提示，优先保留 error/conclusion 段落）注入 Executor 的 `HumanMessage`。
3. **Planner 按需 RAG**：判断 `input_text` 是否包含具体故障/告警实体，若仅为通用巡检模板则跳过前置 RAG，将知识库查询留给发现具体告警后的执行步骤。
4. **条件边兜底**：在 `aiops_service.py` 的 `should_continue` 中若 `not plan and not response` 则路由至 `NODE_REPLANNER`（或其响应节点）生成报告。

## Risks / Trade-offs

- 增加多轮工具调用会略微增加单步耗时与 Token 消耗，通过 `MAX_TOOL_ROUNDS=4` 与后续统一超时配置（Change 5）严格封顶。
