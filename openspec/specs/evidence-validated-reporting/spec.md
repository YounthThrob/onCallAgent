# evidence-validated-reporting Specification

## Purpose
通过程序化 Evidence Validator 强制约束诊断报告区分事实、推断与未验证项，确保每条关键结论引用真实可查的 Evidence ID，并提供证据溯源接口。

## Requirements

### Requirement: 报告强制分离已确认事实、合理推断与未验证项
The generated `DiagnosisReport` MUST contain distinct structured sections for confirmed facts, candidate root causes (with confidence), excluded hypotheses, unverified items, and three-tier remediation suggestions ("立即检查", "建议处置", "高风险操作") with zero execution triggers.

#### Scenario: 缺少 CLS 日志数据时生成报告
- **WHEN** 某次诊断中 CLS 数据源超时或缺少服务映射
- **THEN** 报告将 CLS 缺失明确列入“未验证项”，不编造日志内容，且不声称检查过发布变更或 CMDB 拓扑

### Requirement: Evidence Validator 校验所有引用的 Evidence ID
`EvidenceValidator` MUST verify that every `evidence_id` cited in confirmed facts and candidate root causes exists in PostgreSQL under the same `(tenant_id, run_id)` with `collection_status == "SUCCESS"`, rejecting or downgrading ungrounded claims.

#### Scenario: 模型幻觉编造不存在的 Evidence ID
- **WHEN** 模型输出的候选报告引用了伪造的 `ev-99999` 或引用了采集失败的 Evidence
- **THEN** `EvidenceValidator` 拦截该非法引用，触发一次受限修正或将该陈述降级至“未验证项”，保证最终落库报告的 Evidence 覆盖率与真实性 100%

### Requirement: 证据溯源查询接口严格租户隔离
`GET /api/v2/evidence/{id}` MUST return the stored `Evidence` metadata, query parameters, time range, and masked summary only when the record belongs to the authenticated user's `tenant_id`.

#### Scenario: 值班工程师点击报告中的 Evidence ID 核查原始查询
- **WHEN** 租户 A 用户请求 `GET /api/v2/evidence/{ev_id}` 且该证据属于租户 A
- **THEN** 系统返回 HTTP `200` 及完整查询参数、时间窗口、数据源状态与脱敏摘要
