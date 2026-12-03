"""自动诊断准入策略引擎（并发、冷却、配额、排除规则与防重）"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ACTIVE_DIAGNOSIS_STATUSES, DiagnosisRun, Incident

DEFAULT_EXCLUSIONS = ("Watchdog", "InfoInhibitor")


@dataclass(frozen=True)
class PolicyLimits:
    exclusions: tuple[str, ...] = DEFAULT_EXCLUSIONS
    per_service_concurrency: int = 1
    per_tenant_concurrency: int = 2
    global_concurrency: int = 5
    cooldown_minutes: int = 10
    daily_tenant_quota: int = 100


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    reason: str = ""
    mark_degraded: bool = False


class AutoDiagnosisPolicy:
    """PRD §11 自动诊断策略门控"""

    def __init__(self, limits: Optional[PolicyLimits] = None):
        self.limits = limits or PolicyLimits()

    async def evaluate(
        self,
        session: AsyncSession,
        *,
        incident: Incident,
        overload_protection: bool = False,
    ) -> PolicyDecision:
        if overload_protection:
            return PolicyDecision(allowed=False, reason="系统处于过载保护状态")

        if incident.status in ("RESOLVED", "CLOSED"):
            return PolicyDecision(allowed=False, reason="告警已恢复或关闭，无需诊断")

        if incident.alertname in self.limits.exclusions:
            return PolicyDecision(
                allowed=False,
                reason=f"命中排除告警规则: {incident.alertname}",
            )

        if not incident.target_identifiable:
            return PolicyDecision(
                allowed=False,
                reason="缺少可识别目标（service/app/job/instance/pod），降级跳过完整诊断",
                mark_degraded=True,
            )

        # 1. 同一 Incident 不允许并发重复诊断
        active_inc_count = await session.scalar(
            select(func.count(DiagnosisRun.id)).where(
                DiagnosisRun.tenant_id == incident.tenant_id,
                DiagnosisRun.incident_id == incident.id,
                DiagnosisRun.status.in_(ACTIVE_DIAGNOSIS_STATUSES),
            )
        )
        if (active_inc_count or 0) > 0:
            return PolicyDecision(allowed=False, reason="同一 Incident 已有运行中诊断任务")

        # 2. 全局并发上限
        global_active = await session.scalar(
            select(func.count(DiagnosisRun.id)).where(
                DiagnosisRun.status.in_(ACTIVE_DIAGNOSIS_STATUSES)
            )
        )
        if (global_active or 0) >= self.limits.global_concurrency:
            return PolicyDecision(allowed=False, reason="超过全局诊断并发上限")

        # 3. 租户并发上限
        tenant_active = await session.scalar(
            select(func.count(DiagnosisRun.id)).where(
                DiagnosisRun.tenant_id == incident.tenant_id,
                DiagnosisRun.status.in_(ACTIVE_DIAGNOSIS_STATUSES),
            )
        )
        if (tenant_active or 0) >= self.limits.per_tenant_concurrency:
            return PolicyDecision(allowed=False, reason="超过租户诊断并发上限")

        # 4. 单服务并发上限
        if incident.service:
            svc_active = await session.scalar(
                select(func.count(DiagnosisRun.id)).where(
                    DiagnosisRun.tenant_id == incident.tenant_id,
                    DiagnosisRun.service_name == incident.service,
                    DiagnosisRun.status.in_(ACTIVE_DIAGNOSIS_STATUSES),
                )
            )
            if (svc_active or 0) >= self.limits.per_service_concurrency:
                return PolicyDecision(allowed=False, reason=f"超过服务 {incident.service} 并发上限")

        # 5. 冷却窗口检查（同一 Incident 在冷却期内不重复启动）
        now = datetime.now(timezone.utc)
        cooldown_cutoff = now - timedelta(minutes=self.limits.cooldown_minutes)
        recent_run = await session.scalar(
            select(func.count(DiagnosisRun.id)).where(
                DiagnosisRun.tenant_id == incident.tenant_id,
                DiagnosisRun.incident_id == incident.id,
                DiagnosisRun.created_at >= cooldown_cutoff,
            )
        )
        if (recent_run or 0) > 0:
            return PolicyDecision(
                allowed=False,
                reason=f"命中冷却窗口 ({self.limits.cooldown_minutes} 分钟内已有诊断记录)",
            )

        # 6. 租户每日诊断次数配额
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        daily_count = await session.scalar(
            select(func.count(DiagnosisRun.id)).where(
                DiagnosisRun.tenant_id == incident.tenant_id,
                DiagnosisRun.created_at >= day_start,
            )
        )
        if (daily_count or 0) >= self.limits.daily_tenant_quota:
            return PolicyDecision(allowed=False, reason="超过租户每日自动诊断配额")

        return PolicyDecision(allowed=True, reason="准入通过")


auto_diagnosis_policy = AutoDiagnosisPolicy()
