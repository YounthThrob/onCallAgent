# Design

## Context

PRD-v2.0 §18 要求“报告重要结论 Evidence 覆盖率 100%”；仅靠 Prompt 约束无法满足生产可靠性，必须在 `VALIDATING` 阶段做确定性代码校验。

## Goals / Non-Goals

**Goals:**
- 使用 Pydantic Structured Output 强制模型输出结构化报告对象；
- 用 `EvidenceValidator` 做确定性引用校验、状态校验与禁用词（CMDB/发布变更）核查；
- 提供租户隔离的 `GET /api/v2/evidence/{id}` 溯源 API。

**Non-Goals:**
- 不在本 change 内实现报告人工评分反馈闭环（PRD §24 后续需求）。

## Decisions

1. **两级校验策略**：`EvidenceValidator` 校验失败时，首先将具体违规明细反馈给 Reporter 模型做最多 1 次定点修正；若仍不通过，则由确定性代码剥离非法断言并移入 `unverified_items`，保证流程必收敛。
2. **禁止虚构发布/CMDB 守卫**：因首期无 CMDB/发布平台，校验器检查报告中若出现“经查最近发布/CMDB 负责人”等断言而无对应 `source_type` 证据时，强制标红移除。
3. **只读处置建议**：报告 Schema 中建议项仅为纯文本步骤与风险等级枚举，不包含任何可执行命令回调或按钮协议。

## Risks / Trade-offs

- 严格校验在模型输出质量波动时可能多消耗一次轻量修正调用，但能彻底杜绝“假证据 ID”流入值班群。
