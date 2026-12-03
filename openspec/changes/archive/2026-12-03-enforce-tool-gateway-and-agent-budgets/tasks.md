# Tasks

## 1. Tool Gateway 与调用审计

- [x] 1.1 在 `app/db/models.py` 新增 `ToolInvocation` ORM 模型并生成迁移脚本
- [x] 1.2 实现 `app/agent/tool_gateway.py`（只读白名单、租户/Topic 参数校验、结构化拒绝返回与审计落库）

## 2. 预算控制与受限 Diagnosis Agent

- [x] 2.1 实现 `app/agent/budget_guard.py`（步数、工具数、时长、租户每日 Token 软/硬限制检查与预警事件）
- [x] 2.2 实现 `app/agent/diagnosis_agent.py` 并集成进 `DiagnosisWorkflow` 的 `PLANNING`/`EXECUTING` 阶段，超限时平滑切换至 `DEGRADED`

## 3. 自动化验证

- [x] 3.1 编写测试验证未授权 Topic/写操作被 `ToolGateway` 拒绝并留痕，以及触达步数/工具数/Token 硬上限时自动降级保留已有证据
