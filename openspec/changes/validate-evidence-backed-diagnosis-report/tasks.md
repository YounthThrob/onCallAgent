# Tasks

## 1. 报告数据模型与 Evidence Validator

- [ ] 1.1 在 `app/db/models.py` 新增 `DiagnosisReport` ORM 模型并生成迁移脚本
- [ ] 1.2 定义结构化报告 Pydantic Schema（含 10 项标准区块与三级处置建议）
- [ ] 1.3 实现 `app/services/evidence_validator.py`（校验 `tenant_id`/`run_id` 归属、`collection_status`、无证据断言拦截与 1 次定点修正/降级兜底）

## 2. 报告渲染与证据溯源 API

- [ ] 2.1 实现 `app/services/report_generator.py` 并接入 `DiagnosisWorkflow` 的 `VALIDATING` 与 `GENERATING_REPORT` 阶段，完成后写 Outbox 触发飞书报告通知
- [ ] 2.2 实现 `GET /api/v2/evidence/{id}` 租户隔离查询路由

## 3. 自动化验证

- [ ] 3.1 编写测试覆盖合法证据引用通过、伪造/跨租户 Evidence ID 被拦截降级、缺数据时自动写入未验证项及 `/api/v2/evidence/{id}` 租户隔离
