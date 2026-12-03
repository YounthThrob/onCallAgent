# Design

## Context

PRD-v2.0 明确要求“告警优先于智能”：Alert Gateway 不得导入 LLM、Milvus 或 MCP，且所有业务状态以 PostgreSQL 为唯一事实源。

## Goals / Non-Goals

**Goals:**
- 建立 PostgreSQL 异步数据层与核心告警/租户/Outbox 表结构；
- 实现低延迟（P95 < 1s）、零丢失、幂等的 Alertmanager Webhook 接入服务。

**Non-Goals:**
- 不在本 change 内实现 RabbitMQ 消费与飞书发送（归属 `deliver-raw-feishu-alerts-via-outbox`）；
- 不在本 change 内实现自动诊断触发（归属 M2 `orchestrate-deterministic-diagnosis-workflow`）。

## Decisions

1. **独立路由模块零 AI 依赖**：`app/api/v2/integrations.py` 仅依赖数据库与配置，支持未来通过独立入口 `app/entrypoints/alert_gateway.py` 单独部署。
2. **数据库唯一约束兜底幂等**：
   - `alerts` 建唯一索引 `(tenant_id, fingerprint)`；
   - `incidents` 对活跃/分组建唯一键 `(tenant_id, group_key, active_cycle)` 或按 `group_key` 复用并记录事件幂等键 `(tenant_id, fingerprint, status, starts_at/ends_at)`。
3. **标签兼容映射**：入库时按 PRD §8.2 将缺失的 `service` 依次从 `app`、`job` 提取为规范字段，无法提取时标记 `target_identifiable=False`。

## Risks / Trade-offs

- 并发重复 Webhook 到达时可能触发唯一约束冲突，需使用 PostgreSQL `ON CONFLICT DO UPDATE` / 行锁处理并发幂等。
