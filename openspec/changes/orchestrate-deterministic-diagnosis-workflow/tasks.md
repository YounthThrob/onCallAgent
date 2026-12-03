# Tasks

## 1. 诊断状态机数据模型与准入策略

- [ ] 1.1 在 `app/db/models.py` 新增 `DiagnosisRun`、`DiagnosisStep`、`Evidence` ORM 模型及活跃任务部分唯一索引，生成迁移脚本
- [ ] 1.2 实现 `app/services/auto_diagnosis_policy.py`（排除规则、并发上限、冷却窗口、每日配额与目标可识别检查）

## 2. 确定性 Workflow 与任务管理 API

- [ ] 2.1 实现 `app/workflows/diagnosis_workflow.py`（状态机流转、并行基础采集 Prometheus/CLS/Registry 并落库 `Evidence`）
- [ ] 2.2 实现 `app/workers/diagnosis_worker.py`（消费诊断队列、全局 5 分钟超时控制与协同取消检查）
- [ ] 2.3 实现 `app/api/v2/diagnosis_runs.py`（`GET /{id}`、`GET /{id}/events`、`POST /{id}/cancel`、`POST /{id}/retry`）

## 3. 自动化验证

- [ ] 3.1 编写测试验证同一 Incident 并发防重、冷却与配额拦截、缺映射降级采集、任务取消与超时状态流转
