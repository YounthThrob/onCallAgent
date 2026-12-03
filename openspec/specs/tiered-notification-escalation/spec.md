# tiered-notification-escalation Specification

## Purpose
扩展通知系统支持租户级静态联系人组、腾讯云短信 SMS 与语音消息 VMS 分级升级路由、渠道就绪检查、防电话风暴限流以及死信人工重放。

## Requirements

### Requirement: 静态联系人组加密存储与脱敏展示
`ContactGroup` phone numbers MUST be encrypted at rest in PostgreSQL, MUST be masked (e.g., `138****1234`) in API responses and logs, and every create/update/delete operation MUST write an `AuditLog`.

#### Scenario: 管理员查询联系人组列表
- **WHEN** `tenant_admin` 请求 `GET /api/v2/contact-groups`
- **THEN** 响应中的手机号均以脱敏格式返回，且系统日志中不出现完整明文手机号

### Requirement: 按告警级别分级通知且默认防电话风暴
The notification router MUST default to Feishu-only when `severity` is missing or unknown, escalate `warning` to Feishu + SMS, and escalate `critical` to Feishu + SMS + VMS (unless overridden by tenant policy), with per-recipient rate limiting to prevent call storms.

#### Scenario: 收到无 severity 标签的告警
- **WHEN** 告警标签中不包含 `severity` 字段
- **THEN** 路由器仅触发飞书通知，不拨打任何语音电话或发送短信

### Requirement: SMS/VMS 渠道未就绪时显式暴露不可用原因
When Tencent Cloud SMS or VMS is not enabled or its notification template is not approved, the system MUST explicitly report the unavailable reason in integration health and notification records rather than silently succeeding or claiming channel readiness.

#### Scenario: 语音模板尚未审核通过时触发 critical 告警
- **WHEN** 租户 VMS 配置未启用或模板审核未通过，收到 `severity=critical` 告警
- **THEN** 飞书与短信正常发送，VMS 通知记录标记 `SKIPPED_UNAVAILABLE` 并写明具体不可用原因

### Requirement: 死信通知支持人工重放
Tenant administrators MUST be able to inspect failed/DLQ notifications and trigger an audited manual replay via `POST /api/v2/notifications/{id}/replay`.

#### Scenario: 管理员重放进入死信的失败通知
- **WHEN** 租户管理员对本租户一条 `FAILED` 状态通知发起人工重放
- **THEN** 系统重新投递通知任务、记录审计日志并返回重放结果
