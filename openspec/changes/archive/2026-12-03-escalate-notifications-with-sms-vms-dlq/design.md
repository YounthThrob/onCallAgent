# Design

## Context

PRD-v2.0 §15 要求飞书为基础渠道，SMS/VMS 走腾讯云审核通过的通知类模板，且因暂无正式告警等级规范，电话绝不能默认覆盖所有告警。

## Goals / Non-Goals

**Goals:**
- 实现加密联系人组与可审计 CRUD；
- 实现腾讯云 SMS/VMS 异步包装适配器与模板就绪检查；
- 实现可按租户覆写的分级路由、频控及死信重放接口。

**Non-Goals:**
- 不建设值班排班日历系统（PRD §24 后续需求）；
- 不支持个人微信通知（PRD §4 非目标）。

## Decisions

1. **字段级对称加密**：使用 `cryptography.fernet`（密钥由 Secret Manager 注入）加密 `phone_numbers` 字段，读取展示层统一脱敏。
2. **渠道解耦投递**：同一 Incident 触发多渠道（飞书/SMS/VMS）时拆分为独立 `Notification` 记录，单渠道失败/重试不影响其他渠道送达。
3. **防风暴频控**：针对同一 `(tenant_id, phone_hash, incident_id)` 在冷却窗口内限制 VMS 语音拨打次数（默认 1 次/15 分钟）。

## Risks / Trade-offs

- 腾讯云 SMS/VMS 依赖商务开通与模板审核周期，提前提供渠道配置校验接口可在上线前阻断误配。
