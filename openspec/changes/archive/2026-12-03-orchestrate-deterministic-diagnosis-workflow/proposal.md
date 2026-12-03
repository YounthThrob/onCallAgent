# Proposal

## Why

**值班工程师**可以**在触发 firing 告警后按并发、冷却与配额策略自动运行状态机诊断并采集基础上下文**，从而**在无需人工干预的情况下获得可持久化、可取消、可重试的自动化排查任务**。

当前 v1 AIOps 仅靠前端点击触发、全内存 `MemorySaver` 运行、无策略门控与状态机持久化（对应 PRD-v2.0 §11、§12.1–12.2、§19–20 与里程碑 M2）。必须建立由 RabbitMQ 驱动的 `AutoDiagnosisPolicy` + `DiagnosisWorker` + 确定性基础采集 Workflow，所有状态落 PostgreSQL 并提供任务查询/取消/重试 API。

## What Changes

- 新增 PostgreSQL 表 `diagnosis_runs`、`diagnosis_steps`、`evidence`（持久化每次诊断状态机：`PENDING -> COLLECTING_CONTEXT -> PLANNING -> EXECUTING -> VALIDATING -> GENERATING_REPORT -> COMPLETED` 及异常态 `DEGRADED / FAILED / CANCELLED / TIMEOUT`）；
- 实现 `AutoDiagnosisPolicy` 门控：校验排除告警（`Watchdog`/`InfoInhibitor`）、去重（同一 Incident 不并发创建重复任务）、服务/租户/全局并发上限、10 分钟冷却窗口、每日配额及无目标标识直接降级；
- 实现 `DiagnosisWorker` 与确定性基础采集阶段（并行采集告警全量标签、Service Registry 映射、Prometheus 基础趋势与 CLS 错误日志，每条结果生成持久化 `Evidence`）；
- 实现任务管理 API：`GET /api/v2/diagnosis-runs/{id}`、`GET /api/v2/diagnosis-runs/{id}/events`、`POST /api/v2/diagnosis-runs/{id}/cancel`、`POST /api/v2/diagnosis-runs/{id}/retry`。

## Capabilities

### New Capabilities
- `deterministic-diagnosis-workflow`: 自动诊断准入策略、PostgreSQL 持久化诊断状态机、确定性基础证据采集及任务查询/取消/重试管理。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/services/auto_diagnosis_policy.py`、`app/workers/diagnosis_worker.py`、`app/workflows/diagnosis_workflow.py`、`app/api/v2/diagnosis_runs.py`
- 影响文件：`app/db/models.py`
- 里程碑：M2（真实诊断骨架）
