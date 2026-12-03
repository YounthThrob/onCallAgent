# agent-observability-and-eval Specification

## Purpose
建立面向生产运维 Agent 的全链路可观测性（Tracing + 自身运行 Metrics）、离线故障回放评测门禁以及单仓库多入口容器化部署规范。

## Requirements

### Requirement: 诊断全链路 Trace 与 Token 成本归因
Every `DiagnosisRun` MUST generate and propagate a `trace_id` across Workflow stages, LLM calls, and ToolGateway invocations, recording per-span latency, status, prompt/completion token counts, and estimated cost without blocking execution if the trace exporter is unreachable.

#### Scenario: 完成一次诊断并导出 Trace
- **WHEN** 一次 `DiagnosisRun` 经历基础采集、Agent 推理与报告校验
- **THEN** 观测后端（或本地 JSONL exporter）收到同一 `trace_id` 下的完整父子 Span 树，且每个 LLM Span 包含模型名与 Token 用量

### Requirement: 暴露系统自身核心运维指标
The application MUST expose `/metrics` in Prometheus format covering webhook throughput/errors, Outbox/DLQ lag, notification channel success rates, diagnosis duration/degraded rates, and unnotified-alert discrepancy count.

#### Scenario: 监控系统抓取服务自身指标
- **WHEN** Prometheus 抓取 `GET /metrics`
- **THEN** 响应返回 HTTP `200` 及上述核心业务 Counter/Histogram/Gauge 指标

### Requirement: 离线故障回放评测门禁
The repository MUST provide a deterministic offline evaluation suite (`evals/run_eval.py`) running sanitized golden incident fixtures and asserting minimum thresholds for tool selection accuracy, Evidence ID validity (100%), and zero fabricated CMDB/release claims.

#### Scenario: Prompt 或模型调整后执行离线回归评测
- **WHEN** 工程师运行 `python evals/run_eval.py`
- **THEN** 脚本输出结构化评测报告（工具准确率、Evidence 覆盖率、幻觉率、平均延迟），若任一硬门禁未达标则以非零退出码失败
