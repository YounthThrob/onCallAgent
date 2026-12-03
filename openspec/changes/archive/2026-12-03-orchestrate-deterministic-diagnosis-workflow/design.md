# Design

## Context

PRD-v2.0 §5.1 与 §12 确立了 Workflow-first Hybrid 原则：确定性 Workflow 负责生命周期、重试、超时、并发与基础证据采集，替代 v1 不可控的纯自由规划与进程内 `MemorySaver`。

## Goals / Non-Goals

**Goals:**
- PostgreSQL 持久化状态机与 `Evidence` 落库；
- 严格的准入策略门控（并发、冷却、配额、去重）；
- 确定性基础采集与 `cancel`/`retry` 任务控制接口。

**Non-Goals:**
- 不在本 change 内实现受限 Agent 补充查询与 Token 预算拦截（归属 M3 `enforce-tool-gateway-and-agent-budgets`）；
- 不在本 change 内实现 Evidence Validator 报告校验（归属 M3 `validate-evidence-backed-diagnosis-report`）。

## Decisions

1. **数据库部分唯一索引防重复运行**：在 `diagnosis_runs` 上对 `(tenant_id, incident_id)` 建立部分唯一索引 `WHERE status IN ('PENDING', 'COLLECTING_CONTEXT', 'PLANNING', 'EXECUTING', 'VALIDATING', 'GENERATING_REPORT')`，从存储层杜绝竞态并发。
2. **基础采集并行执行**：在 `COLLECTING_CONTEXT` 阶段使用 `asyncio.gather(..., return_exceptions=True)` 并行查询 Prometheus 与 CLS，单项失败写入 `collection_status=FAILED` 的 `Evidence` 记录而不中断整体。
3. **协同式取消**：Worker 每进入新阶段前检查数据库 `status == CANCELLED`，确保取消生效及时且状态一致。

## Risks / Trade-offs

- 进程崩溃可能导致运行中任务滞留在 `EXECUTING` 状态，需在 Worker 启动或定时巡检中对超过 `max_duration_seconds` 的僵尸任务自动标记 `TIMEOUT`。
