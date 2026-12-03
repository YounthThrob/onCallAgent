# tenant-rbac-and-api-contract Specification

## Purpose
为 v2 管理与查询接口建立统一认证、基于角色的访问控制（RBAC）、服务端强制多租户数据隔离、安全审计与标准化 HTTP 错误响应契约。

## Requirements

### Requirement: 服务端强制多租户数据隔离
Every `/api/v2/*` management and query endpoint MUST derive `tenant_id` from the authenticated principal on the server and MUST reject cross-tenant resource access with HTTP `403` or `404` while recording an `AuditLog` entry.

#### Scenario: 租户 A 尝试读取租户 B 的 Incident
- **WHEN** 已认证的租户 A 用户请求 `GET /api/v2/incidents/{tenant_b_incident_id}`
- **THEN** 系统拒绝返回数据（HTTP `403` 或 `404`），并在 `audit_logs` 表记录一次跨租户越权拦截事件

### Requirement: RBAC 角色权限控制
The API layer MUST enforce RBAC roles so read-only viewers (`tenant_viewer`) cannot mutate tenant configurations, integrations, or service mappings.

#### Scenario: 只读用户尝试修改租户配置
- **WHEN** `tenant_viewer` 角色用户向配置变更接口发起 `POST`/`PUT`/`DELETE` 请求
- **THEN** 系统返回 HTTP `403` 与标准错误体，不执行任何写入

### Requirement: 标准化 v2 API 错误契约与 Request ID
All `/api/v2/*` endpoints MUST use `snake_case` fields, return standard HTTP status codes (never HTTP `200` for failures), and return a uniform error JSON containing `code`, `message`, and `request_id`.

#### Scenario: 请求参数校验失败或资源不存在
- **WHEN** 客户端向 `/api/v2/incidents/non-existent` 发起请求
- **THEN** 系统返回 HTTP `404`，响应头含 `X-Request-ID`，响应体包含 `code`、`message` 和匹配的 `request_id`
