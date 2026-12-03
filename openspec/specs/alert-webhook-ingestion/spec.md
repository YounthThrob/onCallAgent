# alert-webhook-ingestion Specification

## Purpose
提供多租户 Alertmanager Webhook 可靠接入能力，确保告警鉴权校验、幂等去重、Incident 聚合以及事务性 Outbox 写入在返回 2xx 前严格完成。

## Requirements

### Requirement: 基于 integration_key 识别租户并鉴权
The alert gateway MUST resolve `tenant_id` strictly from `integration_key` in the URL path and MUST verify the tenant's configured webhook token or signature, ignoring any `tenant_id` supplied in the request body.

#### Scenario: 非法 Token 或无效 integration_key 请求
- **WHEN** 客户端使用错误 Token 或未知 `integration_key` 调用 `POST /api/v2/integrations/alertmanager/{integration_key}`
- **THEN** 网关返回 HTTP `401` 或 `404`，不写入任何数据库记录

### Requirement: 告警幂等去重与 Incident 分组聚合
The alert gateway MUST deduplicate alerts by `(tenant_id, fingerprint)` and aggregate alerts into an Incident keyed by `(tenant_id, alertmanager_group_key)`.

#### Scenario: Alertmanager 重复投递同一 firing 告警
- **WHEN** 同一 `tenant_id` 与 `fingerprint` 的 `firing` 告警连续推送两次
- **THEN** 系统不创建重复 Alert 或重复 Incident，且不重复生成初始告警通知 Outbox 事件

#### Scenario: 同组告警部分 resolved 但仍有其他 firing 告警
- **WHEN** 一个包含 2 条告警的 Incident 收到其中 1 条的 `resolved` Webhook
- **THEN** 仅更新该条 Alert 状态为 `resolved`，整个 Incident 保持非 `RESOLVED` 状态

### Requirement: 同事务落库 Alert、Incident 与 Outbox
The alert gateway MUST persist Alert, Incident, and `OutboxEvent` within a single PostgreSQL transaction, MUST NOT execute notification or AI calls inside the webhook handler, and MUST return non-2xx if the transaction fails.

#### Scenario: 数据库事务提交失败
- **WHEN** 写入 PostgreSQL 时发生连接断开或约束异常
- **THEN** 事务完整回滚并返回 HTTP `500`/`503`，确保“返回 2xx 的告警零丢失”
