# Tasks

## 1. Outbox Relay 与 RabbitMQ 基础设施

- [x] 1.1 添加 `aio-pika` 依赖并实现 RabbitMQ 连接与 Exchange/Queue/DLQ 拓扑声明模块 `app/core/mq.py`
- [x] 1.2 实现 `app/workers/outbox_relay.py`（`SKIP LOCKED` 轮询 + Publisher Confirms + 状态更新）

## 2. 飞书通知器与 Notification Worker

- [x] 2.1 新增 `Notification` ORM 模型与 Alembic 迁移（含 `(tenant_id, event_id, channel)` 唯一幂等约束）
- [x] 2.2 实现 `app/services/notifiers/feishu.py`（飞书自定义机器人卡片构造、时间戳签名、HTTP 超时与 URL 脱敏）
- [x] 2.3 实现 `app/workers/notification_worker.py`（消费原始告警/恢复事件、指数退避重试与 DLQ 路由）

## 3. 自动化验证

- [x] 3.1 编写测试验证 Outbox 投递幂等性、模拟飞书失败重试并进入 DLQ，以及在禁网 Milvus/LLM 下通知链路正常送达
