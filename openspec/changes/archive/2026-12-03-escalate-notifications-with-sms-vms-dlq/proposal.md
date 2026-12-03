# Proposal

## Why

**租户值班负责人**可以**配置静态联系人组并按告警级别自动升级飞书、腾讯云短信与语音电话通知，且失败任务进入死信支持人工重放**，从而**在严重故障时确保关键告警触达值班人并避免电话风暴**。

M1 仅完成基础飞书通知，面对高优先级生产故障仍缺乏短信与语音电话触达能力（对应 PRD-v2.0 §15 与里程碑 M4）。需要支持租户级加密联系人组、按 `severity` 分级路由（缺省不拨打电话防电话风暴）、腾讯云 SMS/VMS 渠道可用性前置检查以及死信队列人工重放能力。

## What Changes

- 新增 `contact_groups` 表（手机号加密存储，接口与日志默认脱敏，所有变更写 `AuditLog`）及租户隔离 CRUD API（`/api/v2/contact-groups`）；
- 实现腾讯云短信 SMS 与语音消息 VMS 发送适配器，增加渠道开通与模板审核状态自检（未开通或未审核时明确标示不可用原因，绝不谎称可用）；
- 在 `NotificationWorker` 中实现分级升级策略引擎：默认仅飞书、`warning` 为飞书+短信、`critical` 为飞书+短信+电话、`severity` 缺失或未知仅飞书，支持按租户覆写规则与频控防风暴；
- 提供通知死信查询与人工重放接口（`POST /api/v2/notifications/{id}/replay`），原始告警、诊断报告与恢复通知分条记录。

## Capabilities

### New Capabilities
- `tiered-notification-escalation`: 加密静态联系人组、腾讯云 SMS/VMS 分级升级通知、防电话风暴限流与死信人工重放。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/services/notifiers/tencent_sms.py`、`app/services/notifiers/tencent_vms.py`、`app/services/notification_router.py`、`app/api/v2/contact_groups.py`、`app/api/v2/notifications.py`
- 新增依赖：`tencentcloud-sdk-python-sms`、`tencentcloud-sdk-python-vms`、`cryptography`
- 里程碑：M4（通知升级与生产验收）
