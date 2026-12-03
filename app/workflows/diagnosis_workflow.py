"""确定性诊断 Workflow 状态机（PRD §12.1 & §12.2）

状态流转：
PENDING -> COLLECTING_CONTEXT -> PLANNING -> EXECUTING -> VALIDATING -> GENERATING_REPORT -> COMPLETED
异常态：DEGRADED / FAILED / CANCELLED / TIMEOUT
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.factory import TelemetryAdapterFactory, telemetry_adapter_factory
from app.adapters.prometheus import TelemetryResult
from app.db.models import Alert, DiagnosisRun, DiagnosisStep, Evidence, Incident, TenantIntegration
from app.services.service_registry import service_registry_service


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _format_prom_selector(selectors: dict[str, str], fallback_service: str) -> str:
    pairs = dict(selectors or {})
    if not pairs and fallback_service:
        pairs["service"] = fallback_service
    if not pairs:
        return "up"
    inner = ",".join(f'{k}="{v}"' for k, v in sorted(pairs.items()))
    return f"up{{{inner}}}"


class DiagnosisWorkflow:
    """Workflow-first 确定性基础采集与状态机编排器"""

    def __init__(self, adapter_factory: Optional[TelemetryAdapterFactory] = None):
        self.adapter_factory = adapter_factory or telemetry_adapter_factory

    async def _is_cancelled(self, session: AsyncSession, run_id: str) -> bool:
        await session.flush()
        current_status = await session.scalar(
            select(DiagnosisRun.status).where(DiagnosisRun.id == run_id)
        )
        return current_status == "CANCELLED"

    async def _record_step(
        self,
        session: AsyncSession,
        run: DiagnosisRun,
        seq: int,
        stage: str,
        summary: str,
        *,
        status: str = "COMPLETED",
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        step = DiagnosisStep(
            tenant_id=run.tenant_id,
            run_id=run.id,
            seq=seq,
            stage=stage,
            status=status,
            summary=summary,
            details=details or {},
        )
        session.add(step)
        await session.flush()

    async def run(self, session: AsyncSession, run_id: str) -> DiagnosisRun:
        """执行指定 DiagnosisRun 的确定性状态机与基础上下文采集。"""
        run = (await session.execute(select(DiagnosisRun).where(DiagnosisRun.id == run_id))).scalar_one()
        incident = (
            await session.execute(
                select(Incident).where(
                    Incident.id == run.incident_id,
                    Incident.tenant_id == run.tenant_id,
                )
            )
        ).scalar_one()

        if run.status == "CANCELLED":
            return run

        seq = 1
        run.started_at = _utcnow()
        run.status = "COLLECTING_CONTEXT"
        if incident.status == "OPEN":
            incident.status = "INVESTIGATING"
        await session.commit()

        # 1. 采集告警完整上下文 -> Evidence
        alerts = list(
            (
                await session.execute(
                    select(Alert).where(
                        Alert.tenant_id == run.tenant_id,
                        Alert.incident_id == incident.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        alert_ev = Evidence(
            tenant_id=run.tenant_id,
            run_id=run.id,
            source_type="alert",
            source_name="alertmanager",
            query_parameters={"incident_id": incident.id},
            time_range={"first_fired_at": incident.first_fired_at.isoformat()},
            collection_status="SUCCESS",
            summary=f"采集到 {len(alerts)} 条关联告警（alertname={incident.alertname}, service={incident.service}）",
            raw_result_reference={
                "alerts": [
                    {
                        "fingerprint": a.fingerprint,
                        "status": a.status,
                        "labels": a.labels,
                        "annotations": a.annotations,
                    }
                    for a in alerts
                ]
            },
        )
        session.add(alert_ev)
        await self._record_step(
            session, run, seq, "COLLECTING_CONTEXT", f"已采集告警上下文（{len(alerts)} 条告警）"
        )
        seq += 1
        await session.commit()

        if await self._is_cancelled(session, run.id):
            return run

        # 2. 解析 Service Registry Lite
        resolution = await service_registry_service.resolve(
            session,
            tenant_id=run.tenant_id,
            service_name=incident.service,
            environment=incident.environment or "production",
        )
        degraded_reasons: list[str] = []
        reg_ev = Evidence(
            tenant_id=run.tenant_id,
            run_id=run.id,
            source_type="service_registry",
            source_name="service_registry_lite",
            query_parameters={
                "service_name": incident.service,
                "environment": incident.environment or "production",
            },
            time_range={},
            collection_status="SUCCESS" if resolution.mapped else "FAILED",
            summary=(
                f"命中服务映射: topic={resolution.mapping.cls_topic_id}"
                if resolution.mapped and resolution.mapping
                else resolution.reason
            ),
            raw_result_reference={
                "mapped": resolution.mapped,
                "cls_topic_id": resolution.mapping.cls_topic_id if resolution.mapping else "",
            },
        )
        session.add(reg_ev)
        if not resolution.mapped:
            degraded_reasons.append(resolution.reason)

        # 3. 并行采集 Prometheus 趋势与腾讯云 CLS 日志（仅查确定数据源）
        integs = list(
            (
                await session.execute(
                    select(TenantIntegration).where(
                        TenantIntegration.tenant_id == run.tenant_id,
                        TenantIntegration.enabled.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        by_type = {i.integration_type: i for i in integs}

        now_ts = time.time()
        tasks: list[tuple[str, Any]] = []

        if "prometheus" in by_type:
            prom_adapter = self.adapter_factory.build_prometheus(by_type["prometheus"].extra_config)
            selectors = resolution.mapping.prometheus_label_selectors if resolution.mapping else {}
            promql = _format_prom_selector(selectors, incident.service)
            tasks.append(
                (
                    "prometheus",
                    prom_adapter.query_range(promql, start=now_ts - 900, end=now_ts, step="60s"),
                )
            )
        else:
            degraded_reasons.append("租户未配置独立 Prometheus 数据源")

        if resolution.mapped and resolution.mapping and resolution.mapping.cls_topic_id and "tencent_cls" in by_type:
            cls_adapter = self.adapter_factory.build_tencent_cls(by_type["tencent_cls"].extra_config)
            now_ms = int(now_ts * 1000)
            tasks.append(
                (
                    "tencent_cls",
                    cls_adapter.search_logs(
                        topic_id=resolution.mapping.cls_topic_id,
                        authorized_topic_id=resolution.mapping.cls_topic_id,
                        logset_id=resolution.mapping.cls_logset_id,
                        start_time_ms=now_ms - 15 * 60 * 1000,
                        end_time_ms=now_ms,
                        query=resolution.mapping.cls_query_template or "ERROR OR WARN",
                        limit=50,
                    ),
                )
            )

        if tasks:
            results = await asyncio.gather(*(coro for _, coro in tasks), return_exceptions=True)
            for (src_type, _), res in zip(tasks, results):
                if isinstance(res, Exception):
                    ev = Evidence(
                        tenant_id=run.tenant_id,
                        run_id=run.id,
                        source_type=src_type,
                        source_name=src_type,
                        collection_status="FAILED",
                        summary=f"数据源采集异常: {type(res).__name__}",
                        raw_result_reference={"error": str(res)[:300]},
                    )
                    degraded_reasons.append(f"{src_type} 采集异常")
                else:
                    assert isinstance(res, TelemetryResult)
                    ev = Evidence(
                        tenant_id=run.tenant_id,
                        run_id=run.id,
                        source_type=res.source_type,
                        source_name=res.source_name,
                        query_parameters=res.query_parameters,
                        time_range=res.time_range,
                        collection_status=res.collection_status,
                        summary=res.summary,
                        raw_result_reference={"data_preview": res.data[:20] if isinstance(res.data, list) else res.data},
                    )
                    if res.collection_status != "SUCCESS":
                        degraded_reasons.append(f"{res.source_type} 采集状态为 {res.collection_status}")
                session.add(ev)

        await self._record_step(
            session,
            run,
            seq,
            "COLLECTING_CONTEXT",
            "确定性基础遥测采集完成",
            details={"degraded_reasons": degraded_reasons},
        )
        seq += 1
        await session.commit()

        if await self._is_cancelled(session, run.id):
            return run

        # 4. 推进基础状态机完成（M3 将在 PLANNING/EXECUTING/VALIDATING 接入受限 Agent 与 EvidenceValidator）
        for stage_name in ("PLANNING", "EXECUTING", "VALIDATING", "GENERATING_REPORT"):
            if await self._is_cancelled(session, run.id):
                return run
            run.status = stage_name
            await self._record_step(session, run, seq, stage_name, f"阶段 {stage_name} 完成")
            seq += 1
            await session.commit()

        run.finished_at = _utcnow()
        if degraded_reasons:
            run.status = "DEGRADED"
            run.degraded_reason = "; ".join(degraded_reasons)
        else:
            run.status = "COMPLETED"
        await session.commit()
        return run


diagnosis_workflow = DiagnosisWorkflow()
