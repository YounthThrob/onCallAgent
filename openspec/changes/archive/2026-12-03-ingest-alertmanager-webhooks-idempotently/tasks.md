# Tasks

## 1. 建立 PostgreSQL 数据模型与迁移

- [x] 1.1 在 `pyproject.toml` 添加 `sqlalchemy[asyncio]`、`asyncpg`、`alembic` 并初始化 `app/db/session.py`
- [x] 1.2 定义 `Tenant`、`TenantIntegration`、`Incident`、`Alert`、`OutboxEvent` ORM 模型与租户级唯一索引
- [x] 1.3 创建首版 Alembic 迁移脚本并验证建表

## 2. 实现 Alertmanager Webhook 接入与幂等聚合

- [x] 2.1 定义 Alertmanager Webhook Pydantic Schema 与 Payload 大小校验
- [x] 2.2 实现 `AlertIngestionService`：租户鉴权解析、标签规范化、幂等去重、部分/全部 resolved 状态机及单事务写 Outbox
- [x] 2.3 实现 `POST /api/v2/integrations/alertmanager/{integration_key}` 路由并确保零 LLM/Milvus 依赖导入

## 3. 自动化验证

- [x] 3.1 编写集成/单元测试覆盖双租户隔离、重复 firing 幂等、部分 resolved 不关单、全部 resolved 关单及 DB 异常回滚不返 2xx
