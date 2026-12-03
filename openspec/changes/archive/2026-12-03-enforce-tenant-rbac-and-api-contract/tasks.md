# Tasks

## 1. 认证、RBAC 与审计基础设施

- [x] 1.1 新增 `AuditLog` ORM 模型与迁移脚本，实现 `app/services/audit_service.py`
- [x] 1.2 实现 `app/core/auth.py`（JWT/API Token 解析、`Principal(user_id, tenant_id, role)` 与 `require_role` 依赖）
- [x] 1.3 实现 `app/core/exceptions.py` 全局统一错误处理与 `X-Request-ID` 中间件

## 2. 实现租户隔离的 Incident 查询接口

- [x] 2.1 实现 `TenantScopedRepository` 基类与 `IncidentRepository`
- [x] 2.2 实现 `GET /api/v2/incidents` 与 `GET /api/v2/incidents/{id}`（含跨租户访问拦截与审计）

## 3. 自动化验证

- [x] 3.1 编写安全测试验证未认证返回 401、只读角色写操作返回 403、双租户跨租户读取全部被拒绝并生成审计日志、错误体符合标准契约
