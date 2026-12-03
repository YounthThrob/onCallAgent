# service-registry-lite Specification

## Purpose
在无完整 CMDB 环境下维护租户隔离的轻量服务目录（Service Registry Lite），为 Prometheus 指标查询与腾讯云 CLS 日志检索提供确定性映射并禁止盲目猜测 Topic。

## Requirements

### Requirement: 租户管理员维护服务目录映射
Tenant administrators MUST be able to create, list, update, and disable `ServiceMapping` entries scoped to their own `tenant_id`, with every mutation recorded in `AuditLog`.

#### Scenario: 租户管理员新增服务映射
- **WHEN** `tenant_admin` 提交包含 `service_name`、`environment`、`prometheus_label_selectors` 和 `cls_topic_id` 的创建请求
- **THEN** 系统持久化映射记录，在 `audit_logs` 记入变更审计，并返回 HTTP `201`

### Requirement: 确定性服务映射解析且禁止跨 Topic 猜测
`ServiceRegistryResolver` MUST resolve mappings strictly by `(tenant_id, service_name, environment)` where `enabled = true`, and MUST return an explicit unmapped result when no match exists instead of guessing or fuzzy-matching another CLS Topic.

#### Scenario: 告警服务未在服务目录中配置映射
- **WHEN** 诊断流程为租户 A 的 `payment-api`（`production`）解析映射但数据库中无匹配启用记录
- **THEN** 解析器返回 `mapped = False` 及原因 `"缺少服务与日志主题映射"`，不返回任何其他服务或租户的 `cls_topic_id`
