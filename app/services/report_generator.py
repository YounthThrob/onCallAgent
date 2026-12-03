"""ReportGenerator：渲染结构化报告、落库 DiagnosisReport 并写入 Outbox 通知事件"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DiagnosisReport, DiagnosisRun, OutboxEvent
from app.models.diagnosis_report import StructuredDiagnosisReport
from app.services.evidence_validator import evidence_validator


def render_report_markdown(report: StructuredDiagnosisReport) -> str:
    """将校验后的 10 区块结构化报告渲染为人类可读 Markdown。"""
    lines: list[str] = [
        "# 智能运维诊断报告",
        "",
        "## 1. 事件摘要",
        report.incident_summary,
        "",
        "## 2. 已确认事实",
    ]
    if report.confirmed_facts:
        for f in report.confirmed_facts:
            eids = ", ".join(f"`{eid}`" for eid in f.evidence_ids)
            lines.append(f"- {f.statement} （证据: {eids}）")
    else:
        lines.append("- 暂无已确认事实")

    lines.extend(
        [
            "",
            "## 3. Prometheus 指标分析",
            report.prometheus_analysis,
            "",
            "## 4. 腾讯云 CLS 日志分析",
            report.cls_log_analysis,
            "",
            "## 5. 候选根因与置信度",
        ]
    )
    if report.candidate_root_causes:
        for c in report.candidate_root_causes:
            eids = ", ".join(f"`{eid}`" for eid in c.evidence_ids)
            lines.append(f"- [{c.confidence}] {c.hypothesis} （证据: {eids}）")
    else:
        lines.append("- 暂无充分证据支撑的候选根因")

    lines.extend(["", "## 6. 已排除假设"])
    lines.extend([f"- {h}" for h in report.excluded_hypotheses] or ["- 无"])

    lines.extend(["", "## 7. 未验证项"])
    lines.extend([f"- {u}" for u in report.unverified_items] or ["- 无"])

    lines.extend(["", "## 8. 影响范围", report.impact_scope, "", "## 9. 处置建议（仅建议，需人工判断执行）"])
    if report.remediation_suggestions:
        for s in report.remediation_suggestions:
            note = f"（{s.note}）" if s.note else ""
            lines.append(f"- **[{s.category}]** {s.action}{note}")
    else:
        lines.append("- 请值班人员结合原始告警进一步核查")

    lines.extend(["", "## 10. Evidence ID 列表"])
    lines.extend([f"- `{eid}`" for eid in report.evidence_ids] or ["- 无"])
    return "\n".join(lines)


class ReportGenerator:
    """校验、渲染、落库并触发 Outbox 报告通知。"""

    async def finalize_report(
        self,
        session: AsyncSession,
        *,
        run: DiagnosisRun,
        draft: StructuredDiagnosisReport,
    ) -> DiagnosisReport:
        outcome = await evidence_validator.validate_and_sanitize(
            session,
            tenant_id=run.tenant_id,
            run_id=run.id,
            draft=draft,
        )
        markdown = render_report_markdown(outcome.report)

        report_row = DiagnosisReport(
            tenant_id=run.tenant_id,
            run_id=run.id,
            incident_id=run.incident_id,
            structured_payload=outcome.report.model_dump(),
            markdown_content=markdown,
            cited_evidence_ids=outcome.report.evidence_ids,
            validation_passed=outcome.passed_strictly,
            validation_warnings=outcome.warnings,
        )
        session.add(report_row)
        await session.flush()

        # 写入 Outbox 触发异步飞书诊断报告推送
        outbox = OutboxEvent(
            tenant_id=run.tenant_id,
            event_type="diagnosis.report.ready",
            aggregate_type="diagnosis_report",
            aggregate_id=report_row.id,
            idempotency_key=f"diagnosis.report.ready:{run.tenant_id}:{run.id}",
            payload={
                "tenant_id": run.tenant_id,
                "incident_id": run.incident_id,
                "run_id": run.id,
                "report_id": report_row.id,
                "summary": outcome.report.incident_summary,
                "evidence_count": len(outcome.report.evidence_ids),
            },
            status="PENDING",
        )
        session.add(outbox)
        await session.commit()
        return report_row


report_generator = ReportGenerator()
