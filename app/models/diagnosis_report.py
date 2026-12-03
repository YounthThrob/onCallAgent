"""结构化诊断报告 Schema（PRD §14.2 10 项标准区块与三级只读处置建议）"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class GroundedStatement(BaseModel):
    """带真实 Evidence ID 引用的事实或结论条目"""

    statement: str = Field(..., min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)


class CandidateRootCause(BaseModel):
    """候选根因（绝不直接宣称为唯一已确认根因，附置信度与证据 ID）"""

    hypothesis: str = Field(..., min_length=1)
    confidence: Literal["high", "medium", "low"] = "medium"
    evidence_ids: list[str] = Field(default_factory=list)


class RemediationSuggestion(BaseModel):
    """只读人工处置建议（分三级，不含任何自动执行入口）"""

    category: Literal["立即检查", "建议处置", "高风险操作"]
    action: str = Field(..., min_length=1)
    note: str = ""


class StructuredDiagnosisReport(BaseModel):
    """PRD §14.2 10 项标准结构化报告"""

    incident_summary: str
    confirmed_facts: list[GroundedStatement] = Field(default_factory=list)
    prometheus_analysis: str = "未采集到 Prometheus 指标数据"
    cls_log_analysis: str = "未采集到腾讯云 CLS 日志数据"
    candidate_root_causes: list[CandidateRootCause] = Field(default_factory=list)
    excluded_hypotheses: list[str] = Field(default_factory=list)
    unverified_items: list[str] = Field(default_factory=list)
    impact_scope: str = "待人工确认"
    remediation_suggestions: list[RemediationSuggestion] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
