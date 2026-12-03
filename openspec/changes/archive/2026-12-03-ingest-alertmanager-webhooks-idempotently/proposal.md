# Proposal

## Why

**租户运维管理员**可以**通过租户专属 Webhook 接入 Alertmanager 告警并自动完成幂等去重与 Incident 聚合**，从而**保证已确认接收的告警零丢失且不因重复投递产生噪音**。

当前系统无告警接入网关、无数据库持久化与 Incident 模型（对应 PRD-v2.0 §7、§10 与里程碑 M1）。生产环境必须通过租户独立 `integration_key` 鉴权接收 Alertmanager Webhook，并在单事务中完成 Alert、Incident 与 Outbox 事件持久化。

## What Changes

- 引入 PostgreSQL 数据层与 Alembic 迁移，创建 `tenants`、`tenant_integrations`、`incidents`、`alerts`、`outbox_events` 核心表（所有业务表强制含 `tenant_id`）；
- 实现 `POST /api/v2/integrations/alertmanager/{integration_key}` 网关路由，按 `integration_key` 识别租户并校验 Token/签名（绝不信任 Payload 内自报的 `tenant_id`）；
- 实现按 `(tenant_id, fingerprint)` 幂等落库 Alert、按 `(tenant_id, alertmanager_group_key)` 聚合 Incident 生命周期（`OPEN -> INVESTIGATING -> RESOLVED -> CLOSED`），处理重复 `firing`、部分 `resolved` 与全部 `resolved`；
- 保证仅在数据库事务提交（含写入 `outbox_events`）成功后返回 `2xx`，请求内不执行任何通知发送或 LLM/Milvus 调用。

## Capabilities

### New Capabilities
- `alert-webhook-ingestion`: 多租户 Alertmanager Webhook 鉴权接入、标签规范化、幂等去重、Incident 聚合及同事务 Outbox 落库。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/db/`（SQLAlchemy 异步引擎与模型）、`migrations/`、`app/api/v2/integrations.py`、`app/services/alert_ingestion_service.py`
- 新增依赖：`sqlalchemy[asyncio]`、`asyncpg`、`alembic`
- 里程碑：M1（可靠告警与多租户）
