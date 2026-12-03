# deterministic-diagnosis-workflow Specification

## Purpose
建立由告警事件自动触发的确定性诊断工作流状态机、并发与冷却准入策略、基础遥测采集及可持久化的任务生命周期管理能力。

## Requirements

### Requirement: 自动诊断准入策略与并发去重
`AutoDiagnosisPolicy` MUST evaluate firing incidents against exclusion rules (`Watchdog`, `InfoInhibitor`), per-incident active run uniqueness, per-service/per-tenant/global concurrency caps, cooldown windows, and daily quotas before creating a `DiagnosisRun`.

#### Scenario: 同一 Incident 已有运行中诊断任务
- **WHEN** 同一 Incident 在已有 `PENDING` 或 `EXECUTING` 状态的 `DiagnosisRun` 时再次触发策略评估
- **THEN** 策略拒绝创建重复任务并记录跳过原因，确保同一 Incident 不会并发运行两个诊断

#### Scenario: 告警命中排除规则或缺少任何可识别目标
- **WHEN** 收到 `alertname=Watchdog` 或既无 `service`/`app`/`job` 又无 `instance`/`pod` 的告警
- **THEN** 原始告警正常通知，但策略不启动完整诊断（无目标时标记 `DEGRADED`）

### Requirement: 确定性基础采集与持久化状态机
`DiagnosisWorkflow` MUST persist every state transition (`PENDING` through `COMPLETED` / `DEGRADED` / `FAILED` / `CANCELLED` / `TIMEOUT`) to PostgreSQL and MUST deterministically collect alert metadata, Service Registry mapping, Prometheus trend, and CLS error logs as `Evidence` records before invoking any Agent reasoning.

#### Scenario: 缺少服务映射时降级完成基础采集
- **WHEN** 告警服务未配置 `ServiceMapping`
- **THEN** Workflow 跳过 CLS 查询并记录明确缺失原因，仅采集可确定的 Prometheus 指标与告警详情，继续推进状态机

### Requirement: 诊断任务查询、取消与重试
The API MUST expose tenant-scoped endpoints to inspect run status/events, cancel an in-flight run, and retry a failed or timed-out run without allowing arbitrary manual creation of new ad-hoc runs.

#### Scenario: 运维人员取消卡住的诊断任务
- **WHEN** 租户管理员调用 `POST /api/v2/diagnosis-runs/{id}/cancel`
- **THEN** 系统将任务状态更新为 `CANCELLED`，Worker 在下一个检查点终止后续步骤执行
