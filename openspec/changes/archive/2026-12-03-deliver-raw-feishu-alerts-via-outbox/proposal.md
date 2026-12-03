# Proposal

## Why

**值班工程师**可以**在告警入库后通过 Outbox 与消息队列异步收到飞书原始告警通知**，从而**确保在 AI 或知识库故障时原始告警仍能在 30 秒内可靠送达**。

当前系统没有任何异步通知链路与消息解耦机制（对应 PRD-v2.0 §5.2、§6、§15.1 与里程碑 M1）。必须通过 PostgreSQL Outbox Relay -> RabbitMQ -> Notification Worker 投递各租户独立的飞书自定义机器人原始告警与恢复通知，完全隔离于 AI 诊断链路。

## What Changes

- 实现 `OutboxRelay` 后台进程：使用 `SELECT ... FOR UPDATE SKIP LOCKED` 轮询未发布的 `outbox_events` 并可靠投递至 RabbitMQ（开启 Publisher Confirms）；
- 新增 `notifications` 表记录每次通知的渠道、租户、Incident、类型（`RAW_ALERT` / `RESOLVED` / `DIAGNOSIS_REPORT`）、重试次数与发送结果；
- 实现 `NotificationWorker` 与飞书自定义机器人发送器（支持签名校验、指数退避重试、单租户限流与超过重试上限进入死信队列 DLQ）；
- 严禁在 `outbox-relay` 与 `notification-worker` 中导入任何 LLM、Milvus 或 MCP 模块。

## Capabilities

### New Capabilities
- `raw-alert-feishu-notification`: 基于 Outbox + RabbitMQ 的异步原始告警/恢复通知投递与飞书自定义机器人可靠发送（含重试、记录与死信）。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/workers/outbox_relay.py`、`app/workers/notification_worker.py`、`app/services/notifiers/feishu.py`
- 新增依赖：`aio-pika`
- 里程碑：M1（可靠告警与多租户）
