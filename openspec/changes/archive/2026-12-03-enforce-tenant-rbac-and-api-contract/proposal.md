# Proposal

## Why

**租户管理员**可以**使用统一认证与 RBAC 仅查看和管理本租户的告警、诊断与配置接口**，从而**防止跨租户越权访问并获得一致的 API 错误契约**。

当前 v1 接口完全无认证、无租户上下文、无审计日志，且命名与错误契约高度分裂（`Id`/`sessionId`/`session_id` 混用、业务异常返回 HTTP 200 等，对应 PRD-v2.0 §7、§17.1、§20.1 与里程碑 M1）。

## What Changes

- 引入统一身份认证（JWT / API Token）与 RBAC 角色（`platform_admin`、`tenant_admin`、`tenant_viewer`）依赖注入中间件，所有查询与写操作强制由服务端注入 `tenant_id` 过滤条件；
- 新增 `audit_logs` 表，记录所有配置变更、敏感资源操作及被拒绝的跨租户访问尝试；
- 实现 `GET /api/v2/incidents` 与 `GET /api/v2/incidents/{id}` 租户隔离查询接口；
- 确立 v2 API 全局规范：统一 `snake_case` 字段命名、标准 HTTP 状态码与统一错误响应结构（`code`、`message`、`request_id`、`details`），并为每次请求注入 `X-Request-ID`。

## Capabilities

### New Capabilities
- `tenant-rbac-and-api-contract`: 统一认证、服务端强制租户隔离、RBAC 权限校验、跨租户审计拦截以及标准化的 v2 API 错误契约。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/core/auth.py`、`app/core/exceptions.py`、`app/api/v2/incidents.py`、`app/services/audit_service.py`
- 影响文件：`app/main.py`、`app/db/models.py`
- 里程碑：M1（多租户与安全隔离）
