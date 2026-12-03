# Design

## Context

PRD-v2.0 §5.2 将“告警优先于智能”定为核心红线：任何 AI 故障不得阻断原始告警通知，且飞书 Webhook 密钥必须按租户隔离且不得明文落日志。

## Goals / Non-Goals

**Goals:**
- 建立 PostgreSQL Outbox -> RabbitMQ -> Notification Worker 的可靠异步投递管道；
- 实现飞书自定义机器人签名发送、重试、审计记录与 DLQ。

**Non-Goals:**
- 不在本 change 内实现腾讯云短信 SMS、语音 VMS 与多级升级策略（归属 M4 `escalate-notifications-with-sms-vms-dlq`）。

## Decisions

1. **Outbox Relay 并发安全**：采用 `FOR UPDATE SKIP LOCKED` 批量拉取（batch=50），支持多实例水平扩展。
2. **消费幂等**：`notifications` 表以 `(tenant_id, event_id, channel)` 建唯一约束，防止 RabbitMQ 至少一次投递导致重复发飞书。
3. **飞书 Webhook 脱敏**：错误日志仅记录 `tenant_id` 与 Webhook ID 哈希，不输出完整 URL 或签名密钥。

## Risks / Trade-offs

- Outbox 轮询间隔（如 500ms）会带来极小的亚秒级延迟，但换取了 100% 事务一致性与零告警丢失，远优于 P95 < 30s 的目标。
