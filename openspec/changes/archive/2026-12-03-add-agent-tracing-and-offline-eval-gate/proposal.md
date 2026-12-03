# Proposal

## Why

**AI 工程团队**可以**在全链路追踪中查看每次诊断的节点耗时与 Token 成本，并在变更前运行自动化单测与历史故障回放评测**，从而**持续量化诊断质量并防止 Prompt 或模型调整引发线上退化**。

当前仓库既无 Agent 链路追踪（无法定位单步耗时、工具失败率与 Token 成本归因），也完全缺少 `tests/` 目录与离线评测集（对应 PRD-v2.0 §21.2 与里程碑 M4）。真实 Agent 项目必须将 Tracing、Metrics 与 Golden Dataset 离线评测作为上线与迭代的硬门禁。

## What Changes

- 接入 OpenTelemetry / Langfuse（可配置开关与 exporter），为每次 `DiagnosisRun` 透传 `trace_id`，完整记录 Workflow 节点、LLM 调用（模型、延迟、Token、估算成本）及 ToolGateway 调用 Span；
- 暴露 Prometheus 自身业务指标 `/metrics`（Webhook 接收量/延迟、Outbox/DLQ 积压、各通知渠道成功率、诊断耗时/降级率、Token 与配额使用率、告警未通知差异数）；
- 建立 `tests/` 自动化测试框架与 `evals/` 离线故障回放评测集（脱敏 CPU/内存/磁盘/慢响应/服务不可用与缺失映射场景），实现命令行评测脚本输出工具选择准确率、Evidence 覆盖率与幻觉率报告；
- 补充容器化部署清单（单仓库多入口 `Dockerfile` 与 `docker-compose.yml`，覆盖 `alert-gateway`、`outbox-relay`、`notification-worker`、`diagnosis-worker`、`web-api`）。

## Capabilities

### New Capabilities
- `agent-observability-and-eval`: Agent 全链路 Tracing、系统自身业务指标暴露、历史故障回放离线评测门禁与多入口容器化部署。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/core/telemetry.py`、`app/core/metrics.py`、`evals/datasets/`、`evals/run_eval.py`、`Dockerfile`
- 新增依赖：`opentelemetry-api`、`opentelemetry-sdk`、`prometheus-client`
- 里程碑：M4（可观测性与生产验收）
