# aiops-execution-loop Specification

## Purpose
修复 AIOps 诊断编排中的上下文断裂、单轮工具调用截断、评估信息丢失与空报告退出缺陷，使多步排查具备连贯推理与完整工具链执行能力。

## Requirements

### Requirement: Executor 继承前序步骤上下文
The executor node MUST include the original diagnosis objective and structured summaries of completed `past_steps` in its prompt context when executing the current step.

#### Scenario: 第二步依赖第一步查询到的服务名
- **WHEN** 步骤 1 查出异常服务为 `order-service`，步骤 2 任务为“查询该服务的最近错误日志”
- **THEN** Executor 构造给 LLM 的消息上下文包含步骤 1 的执行结果，使工具调用能够准确传入 `order-service`

### Requirement: Executor 支持有界多轮工具调用
The executor node MUST loop tool execution while the model returns `tool_calls` up to a configured `max_tool_rounds` limit, rather than terminating after a single tool round with empty content.

#### Scenario: 单步需要链式调用三个工具
- **WHEN** 模型在单步内依次触发 `search_topic_by_service_name`、`get_current_timestamp` 和 `search_log`
- **THEN** Executor 完成三轮工具执行并返回最终基于日志内容生成的非空步骤结论

#### Scenario: 单步触达工具轮次上限
- **WHEN** 模型连续触发工具调用达到 `max_tool_rounds`
- **THEN** Executor 停止继续调用工具，请求模型基于已收集工具输出总结本步结果并标记已达轮次上限

### Requirement: Replanner 使用结构化摘要而非 300 字符硬截断
The replanner node MUST preserve key findings, error signatures, and tool failure status from `past_steps` instead of blindly slicing every step result at 300 characters.

#### Scenario: 工具返回 1500 字符告警与日志详情
- **WHEN** Executor 步骤输出超过 300 字符且关键异常位于第 800 字符之后
- **THEN** Replanner 接收到的评估上下文完整保留关键异常摘要，且若发生长度压缩须显式标注省略范围

### Requirement: 防止空计划无响应提前结束
The workflow conditional edge MUST route to response generation whenever `plan` is empty and `response` is empty, guaranteeing every diagnosis run produces a final report or fallback summary.

#### Scenario: Planner 返回空计划或 Replanner 异常未生成响应
- **WHEN** 图状态流转到条件边时 `plan == []` 且 `response == ""`
- **THEN** 工作流生成兜底诊断摘要后再进入 `END`，不会返回空字符串报告
