# readonly-telemetry-adapters Specification

## Purpose
提供面向真实生产环境的租户独立、只读的 Prometheus 指标查询与腾讯云 CLS 日志检索适配器，强制限制查询范围、脱敏敏感字段并在生产模式下禁止加载 Mock 实现。

## Requirements

### Requirement: 生产环境启动期拒绝 Mock Connector
The adapter factory MUST inspect `APP_ENV` at startup and MUST fail fast if any Mock Prometheus or Mock CLS connector is configured when `APP_ENV == "production"`.

#### Scenario: 生产模式配置了 Mock CLS 适配器
- **WHEN** `APP_ENV=production` 且配置启用了本地 Mock CLS Server 或 Mock Adapter
- **THEN** 应用在启动自检阶段抛出致命配置错误并拒绝启动

### Requirement: 租户独立的真实 Prometheus 只读查询
`PrometheusQueryAdapter` MUST authenticate with the target tenant's read-only credentials, enforce request timeout and max time-range bounds, and return structured metric series or explicit failure status.

#### Scenario: 查询租户 A 的告警前后指标趋势
- **WHEN** 诊断流程请求租户 A 的 Prometheus `query_range` 指标
- **THEN** 适配器使用租户 A 的专属端点与只读凭证返回结构化时序摘要，并记录查询参数、时间范围与耗时

### Requirement: 租户独立的腾讯云 CLS 只读检索与脱敏
`TencentCLSAdapter` MUST query only the authorized `(region, logset_id, topic_id)` resolved from Service Registry Lite, enforce a hard row limit, and mask sensitive fields (tokens, passwords, phone numbers) before returning results.

#### Scenario: 查询 CLS 日志且日志中包含手机号与 Bearer Token
- **WHEN** 适配器从租户 A 的授权 Topic 检索到包含手机号和 `Bearer xxx` 的错误日志
- **THEN** 返回的日志摘要与原始引用已对手机号和 Token 完成脱敏，且返回条数不超过配置上限
