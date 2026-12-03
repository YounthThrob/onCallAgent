# Proposal

## Why

**值班工程师**可以**查看经过 Evidence Validator 校验、明确区分已确认事实、合理推断与未验证项的诊断报告**，从而**快速验证每条结论的真实数据来源并避免被模型幻觉误导**。

当前 v1 仅靠 Prompt 叮嘱“严禁编造数据”，没有任何程序化证据校验机制（对应 PRD-v2.0 §5.3、§14、§20 与里程碑 M3）。必须引入结构化报告模型、`EvidenceValidator` 校验器与 `GET /api/v2/evidence/{id}` 溯源接口，确保每条重要结论均绑定真实 `Evidence ID`，且严禁虚构不存在的 CMDB 或发布变更信息。

## What Changes

- 新增 `diagnosis_reports` 表存储结构化诊断报告（事件摘要、已确认事实、Prometheus 指标分析、CLS 日志分析、候选根因与置信度、已排除假设、未验证项、影响范围、三级处置建议与引用 `evidence_ids`）；
- 实现 `EvidenceValidator`（位于 Workflow `VALIDATING` 阶段）：校验报告引用的所有 `Evidence ID` 均真实存在且属于当前 `tenant_id` 与 `run_id`，拦截/降级无证据支撑的事实断言以及虚构的 CMDB/发布变更宣称；
- 实现 `ReportGenerator`（位于 `GENERATING_REPORT` 阶段）：渲染人类可读的 Markdown/飞书卡片报告，处置建议明确分类为“立即检查 / 建议处置 / 高风险操作”且不提供执行入口；
- 实现 `GET /api/v2/evidence/{id}` 租户隔离证据详情溯源接口，并将诊断完成报告通过 Outbox 投递至飞书渠道。

## Capabilities

### New Capabilities
- `evidence-validated-reporting`: 结构化事实/推断分离报告生成、程序化 Evidence Validator 幻觉拦截与 Evidence ID 溯源查询。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/services/evidence_validator.py`、`app/services/report_generator.py`、`app/api/v2/evidence.py`
- 影响文件：`app/db/models.py`、`app/workflows/diagnosis_workflow.py`
- 里程碑：M3（Hybrid Agent 与证据）
