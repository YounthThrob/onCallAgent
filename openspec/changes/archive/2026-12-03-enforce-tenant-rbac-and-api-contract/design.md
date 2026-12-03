# Design

## Context

v1 API 缺乏认证与错误契约一致性；PRD-v2.0 §7.2 明确要求任何查询必须在服务层强制加入 `tenant_id`，绝不依赖前端传参。

## Goals / Non-Goals

**Goals:**
- 提供可复用的 FastAPI 认证与 RBAC 依赖（`get_current_principal`、`require_role`）；
- 建立全局异常处理器与 `AuditLog` 落库服务；
- 提供首批租户隔离的 Incident 查询接口。

**Non-Goals:**
- 不建设复杂外部 SSO/OIDC 登录门户（首期支持签名 JWT 与租户 API Token，预留 OIDC 扩展点）。

## Decisions

1. **TenantScopedRepository 基类**：所有仓储方法强制接收 `tenant_id: UUID` 作为首参数并在 SQL `WHERE` 子句中拼入 `tenant_id == :tenant_id`，从代码结构杜绝漏过滤。
2. **统一异常处理器**：在 `app/main.py` 注册 `AppError`、`RequestValidationError`、`Exception` 处理器，输出统一 `{code, message, request_id, details}`。
3. **跨租户探测不暴露存在性**：对普通租户用户返回 `404`（或统一 `403`）并异步写入 `audit_logs`。

## Risks / Trade-offs

- 为保持向后兼容，v1 路由 `/api/chat` 等暂时保留原格式，新能力全部收口在 `/api/v2/*`。
