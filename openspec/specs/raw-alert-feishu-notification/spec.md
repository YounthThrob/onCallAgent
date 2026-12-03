# raw-alert-feishu-notification Specification

## Purpose
通过 Outbox 模式与 RabbitMQ 实现原始告警通知与 AI 诊断的彻底解耦，确保各租户的飞书原始告警及恢复通知具备幂等、重试与死信兜底能力。

## Requirements

### Requirement: Outbox Relay 可靠投递事件至 RabbitMQ
The Outbox Relay MUST poll pending `outbox_events` with row-level locking (`SKIP LOCKED`), publish messages with broker confirmation, and mark events as published only after RabbitMQ confirms receipt.

#### Scenario: RabbitMQ 短暂不可用后恢复
- **WHEN** `outbox_events` 已写入数据库但 RabbitMQ 暂时断开连接
- **THEN** Outbox Relay 保持事件为 `PENDING` 并按退避间隔重试，待 RabbitMQ 恢复后成功投递且不丢失事件

### Requirement: 飞书原始告警发送不依赖 AI 组件
The Notification Worker MUST send tenant-scoped Feishu custom bot notifications (with optional HMAC signing) for `firing` and `resolved` events without importing or calling LLM, Milvus, Prometheus, or CLS.

#### Scenario: LLM 与 Milvus 全部宕机时收到新告警
- **WHEN** LLM API 与 Milvus 均不可达且系统收到租户 A 的 firing 告警
- **THEN** Notification Worker 使用租户 A 独立的飞书 Webhook 成功送达原始告警卡片并在 `notifications` 表记为 `SENT`

### Requirement: 发送失败退避重试与死信隔离
The Notification Worker MUST retry transient Feishu HTTP failures with exponential backoff and route permanently failed messages to a Dead Letter Queue (DLQ) while recording failure reasons.

#### Scenario: 飞书 Webhook 持续返回 500 超过重试上限
- **WHEN** 飞书接口连续失败达到最大重试次数
- **THEN** 消息转入通知死信队列，`notifications` 表记录 `FAILED` 状态与脱敏后的错误摘要（不含完整 Webhook URL）
