# Tasks

## 1. 加密联系人组管理

- [x] 1.1 在 `app/db/models.py` 新增 `ContactGroup` ORM 模型（手机号密文字段）并生成迁移脚本
- [x] 1.2 实现 `app/api/v2/contact_groups.py`（RBAC 保护、脱敏返回与全量变更审计）

## 2. 腾讯云 SMS/VMS 适配器与分级路由

- [x] 2.1 实现 `app/services/notifiers/tencent_sms.py` 与 `tencent_vms.py`（`asyncio.to_thread` 封装、渠道/模板可用性检查与脱敏日志）
- [x] 2.2 实现 `app/services/notification_router.py`（分级规则、租户覆写、语音防风暴频控）并集成到 `NotificationWorker`
- [x] 2.3 实现 `app/api/v2/notifications.py` 支持查询失败/死信通知及 `POST /{id}/replay` 人工重放

## 3. 自动化验证

- [x] 3.1 编写测试验证手机号落库加密与输出脱敏、缺失 `severity` 不拨打电话、未审核模板明确报错、及死信人工重放与租户隔离
