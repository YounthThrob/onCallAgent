# Tasks

## 1. 数据模型与迁移

- [x] 1.1 在 `app/db/models.py` 新增 `ServiceMapping` ORM 模型及 `(tenant_id, service_name, environment)` 唯一约束并生成迁移脚本

## 2. CRUD 接口与解析服务

- [x] 2.1 实现 `app/services/service_registry.py`（租户隔离仓储、PromQL 选择器基础校验、确定性 `resolve()` 方法及审计记录）
- [x] 2.2 实现 `app/api/v2/service_mappings.py`（`POST/GET/PUT/DELETE` 接口，受 `tenant_admin` RBAC 保护）

## 3. 自动化验证

- [x] 3.1 编写测试验证双租户服务映射隔离、唯一键冲突返回 409、缺失映射明确返回 `mapped=False` 且不跨 Topic 猜测
