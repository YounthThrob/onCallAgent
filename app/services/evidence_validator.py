"""EvidenceValidator：程序化证据真实性校验与防幻觉拦截器（PRD §5.1 & §14）

规则：
1. 每条 confirmed_facts 和 candidate_root_causes 引用的 evidence_id 必须存在于数据库，
   归属当前 (tenant_id, run_id)，且 collection_status == "SUCCESS"
2. 非法引用、伪造 ID、跨租户 ID 或采集失败的引用将被剥离并将对应陈述降级至 unverified_items
3. 因首期无 CMDB 与发布平台，拦截任何声称“已查询 CMDB/发布变更”的幻觉陈述并降级
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Evidence
from app.models.diagnosis_report import (
    CandidateRootCause,
    GroundedStatement,
    StructuredDiagnosisReport,
)

_FABRICATED_SOURCE_PHRASES = (
    "经查发布平台",
    "经查cmdb",
    "最近发布变更显示",
    "cmdb负责人",
    "已核查发布记录",
)


@dataclass
class ValidationOutcome:
    report: StructuredDiagnosisReport
    passed_strictly: bool
    warnings: list[str] = field(default_factory=list)


class EvidenceValidator:
    """确定性证据校验与幻觉降级器"""

    async def validate_and_sanitize(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        run_id: str,
        draft: StructuredDiagnosisReport,
    ) -> ValidationOutcome:
        rows = list(
            (
                await session.execute(
                    select(Evidence).where(
                        Evidence.tenant_id == tenant_id,
                        Evidence.run_id == run_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        valid_ids = {e.id for e in rows if e.collection_status == "SUCCESS"}
        failed_sources = [f"{e.source_type}: {e.summary}" for e in rows if e.collection_status != "SUCCESS"]

        warnings: list[str] = []
        clean_facts: list[GroundedStatement] = []
        clean_causes: list[CandidateRootCause] = []
        unverified = list(draft.unverified_items)

        # 补充采集失败的数据源至未验证项
        for fs in failed_sources:
            note = f"数据源未就绪或采集失败 ({fs})"
            if note not in unverified:
                unverified.append(note)

        # 1. 校验已确认事实
        for fact in draft.confirmed_facts:
            low = fact.statement.lower()
            if any(p in low for p in _FABRICATED_SOURCE_PHRASES):
                warnings.append(f"拦截疑似虚构 CMDB/发布断言: {fact.statement[:60]}")
                unverified.append(f"[已降级-无数据源支撑] {fact.statement}")
                continue

            good_ids = [eid for eid in fact.evidence_ids if eid in valid_ids]
            bad_ids = [eid for eid in fact.evidence_ids if eid not in valid_ids]
            if bad_ids:
                warnings.append(f"事实引用了无效/失败/跨租户 Evidence ID: {bad_ids}")
            if not good_ids:
                warnings.append(f"事实缺少有效 Evidence ID，已降级为未验证项: {fact.statement[:60]}")
                unverified.append(f"[缺少真实证据] {fact.statement}")
                continue

            clean_facts.append(GroundedStatement(statement=fact.statement, evidence_ids=good_ids))

        # 2. 校验候选根因
        for cause in draft.candidate_root_causes:
            low = cause.hypothesis.lower()
            if any(p in low for p in _FABRICATED_SOURCE_PHRASES):
                warnings.append(f"拦截候选根因中疑似虚构 CMDB/发布断言: {cause.hypothesis[:60]}")
                unverified.append(f"[已降级-无数据源支撑] {cause.hypothesis}")
                continue

            good_ids = [eid for eid in cause.evidence_ids if eid in valid_ids]
            bad_ids = [eid for eid in cause.evidence_ids if eid not in valid_ids]
            if bad_ids:
                warnings.append(f"候选根因引用了无效 Evidence ID: {bad_ids}")
            if not good_ids:
                warnings.append(f"候选根因缺少有效 Evidence ID，已降级为未验证项: {cause.hypothesis[:60]}")
                unverified.append(f"[缺少真实证据] {cause.hypothesis}")
                continue

            clean_causes.append(
                CandidateRootCause(
                    hypothesis=cause.hypothesis,
                    confidence=cause.confidence,
                    evidence_ids=good_ids,
                )
            )

        # 3. 汇总全局有效引用的 Evidence ID 列表（100% 真实有效）
        cited: list[str] = []
        for f in clean_facts:
            for eid in f.evidence_ids:
                if eid not in cited:
                    cited.append(eid)
        for c in clean_causes:
            for eid in c.evidence_ids:
                if eid not in cited:
                    cited.append(eid)

        sanitized = StructuredDiagnosisReport(
            incident_summary=draft.incident_summary,
            confirmed_facts=clean_facts,
            prometheus_analysis=draft.prometheus_analysis,
            cls_log_analysis=draft.cls_log_analysis,
            candidate_root_causes=clean_causes,
            excluded_hypotheses=draft.excluded_hypotheses,
            unverified_items=unverified,
            impact_scope=draft.impact_scope,
            remediation_suggestions=draft.remediation_suggestions,
            evidence_ids=cited,
        )
        return ValidationOutcome(
            report=sanitized,
            passed_strictly=(len(warnings) == 0),
            warnings=warnings,
        )


evidence_validator = EvidenceValidator()
