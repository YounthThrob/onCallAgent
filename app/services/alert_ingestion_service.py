"""Alertmanager 告警接入与幂等聚合服务（零 LLM/Milvus/MCP 依赖）

职责：
1. 严格通过 URL 中的 integration_key 识别租户并验证 Token 或 HMAC-SHA256 签名
2. 规范化标签（service <- app <- job）并判定 target_identifiable
3. 单事务内完成 Alert 幂等去重、Incident 分组聚合（firing/部分 resolved/全部 resolved）与 OutboxEvent 写入
4. 绝不在 Webhook 请求内执行通知发送或 AI 诊断
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Alert, Incident, OutboxEvent, Tenant, TenantIntegration
from app.models.alertmanager import AlertmanagerAlertItem, AlertmanagerWebhookPayload


class IntegrationNotFoundError(Exception):
    """integration_key 无效、未启用或租户已禁用。"""


class WebhookAuthError(Exception):
    """Webhook Token 或 HMAC 签名校验失败。"""


@dataclass
class IngestResult:
    incident_id: str
    tenant_id: str
    incident_status: str
    firing_alerts: int
    resolved_alerts: int
    new_or_updated_alerts: int
    outbox_events_created: int
    deduplicated: bool


def _parse_rfc3339(ts: Optional[str]) -> Optional[datetime]:
    if not ts or ts.startswith("0001-01-01"):
        return None
    try:
        normalized = ts.replace("Z", "+00:00", 1)
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _compute_fingerprint(item: AlertmanagerAlertItem) -> str:
    if item.fingerprint and item.fingerprint.strip():
        return item.fingerprint.strip()
    canonical = json.dumps(item.labels, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def _normalize_labels(labels: dict[str, Any]) -> tuple[str, str, str, str, str, bool]:
    """按 PRD §8.2 规范化标签并判断是否具备可识别目标。"""
    service = str(
        labels.get("service")
        or labels.get("app")
        or labels.get("job")
        or ""
    ).strip()
    environment = str(labels.get("environment") or labels.get("env") or "").strip()
    severity = str(labels.get("severity") or "").strip().lower()
    instance = str(labels.get("instance") or "").strip()
    pod = str(labels.get("pod") or "").strip()
    target_identifiable = bool(service or instance or pod)
    return service, environment, severity, instance, pod, target_identifiable


def _verify_auth(
    integration: TenantIntegration,
    raw_body: bytes,
    authorization: Optional[str],
    webhook_token: Optional[str],
    webhook_signature: Optional[str],
) -> None:
    secret = integration.webhook_secret
    if integration.auth_mode == "hmac-sha256":
        if not webhook_signature:
            raise WebhookAuthError("缺少 Webhook HMAC 签名头")
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        provided = webhook_signature.removeprefix("sha256=").strip()
        if not hmac.compare_digest(expected, provided):
            raise WebhookAuthError("Webhook HMAC 签名校验失败")
        return

    # 默认 bearer / token 鉴权
    provided_token = ""
    if authorization and authorization.lower().startswith("bearer "):
        provided_token = authorization[7:].strip()
    elif webhook_token:
        provided_token = webhook_token.strip()

    if not provided_token or not hmac.compare_digest(secret, provided_token):
        raise WebhookAuthError("Webhook Token 鉴权失败")


class AlertIngestionService:
    """Alertmanager Webhook 事务性接入服务"""

    async def ingest_alertmanager_webhook(
        self,
        session: AsyncSession,
        *,
        integration_key: str,
        payload: AlertmanagerWebhookPayload,
        raw_body: bytes,
        authorization: Optional[str] = None,
        webhook_token: Optional[str] = None,
        webhook_signature: Optional[str] = None,
    ) -> IngestResult:
        # 1. 严格按 integration_key 查找租户集成配置（绝不信任请求体自报的 tenant_id）
        stmt = (
            select(TenantIntegration, Tenant)
            .join(Tenant, TenantIntegration.tenant_id == Tenant.id)
            .where(
                TenantIntegration.integration_key == integration_key,
                TenantIntegration.integration_type == "alertmanager",
                TenantIntegration.enabled.is_(True),
                Tenant.enabled.is_(True),
            )
        )
        row = (await session.execute(stmt)).first()
        if row is None:
            raise IntegrationNotFoundError(f"无效或已禁用的 integration_key: {integration_key}")

        integration: TenantIntegration = row[0]
        tenant_id = integration.tenant_id

        # 2. 校验 Token / 签名
        _verify_auth(
            integration=integration,
            raw_body=raw_body,
            authorization=authorization,
            webhook_token=webhook_token,
            webhook_signature=webhook_signature,
        )

        now = datetime.now(timezone.utc)
        group_key = payload.groupKey.strip()

        # 3. 单事务内完成 Incident + Alert + OutboxEvent 持久化
        try:
            inc_stmt = select(Incident).where(
                Incident.tenant_id == tenant_id,
                Incident.alertmanager_group_key == group_key,
            )
            incident = (await session.execute(inc_stmt)).scalar_one_or_none()
            is_new_incident = incident is None
            previous_incident_status = incident.status if incident else None

            common_service, common_env, common_sev, _, _, common_identifiable = _normalize_labels(
                {**payload.groupLabels, **payload.commonLabels}
            )
            common_alertname = str(
                payload.commonLabels.get("alertname")
                or payload.groupLabels.get("alertname")
                or payload.alerts[0].labels.get("alertname")
                or ""
            )
            common_summary = str(
                payload.commonAnnotations.get("summary")
                or payload.commonAnnotations.get("description")
                or payload.alerts[0].annotations.get("summary")
                or ""
            )

            if incident is None:
                incident = Incident(
                    tenant_id=tenant_id,
                    alertmanager_group_key=group_key,
                    status="OPEN" if payload.status == "firing" else "RESOLVED",
                    alertname=common_alertname,
                    service=common_service,
                    environment=common_env,
                    severity=common_sev,
                    target_identifiable=common_identifiable,
                    summary=common_summary,
                    group_labels=dict(payload.groupLabels),
                    common_labels=dict(payload.commonLabels),
                    first_fired_at=now,
                    last_updated_at=now,
                )
                session.add(incident)
                await session.flush()

            new_or_updated_alerts = 0
            any_new_firing = False

            for item in payload.alerts:
                fp = _compute_fingerprint(item)
                service, env, sev, instance, pod, identifiable = _normalize_labels(item.labels)
                alertname = str(item.labels.get("alertname") or common_alertname or "")
                starts_at = _parse_rfc3339(item.startsAt)
                ends_at = _parse_rfc3339(item.endsAt)
                event_key = f"{tenant_id}:{fp}:{item.status}:{item.startsAt or ''}:{item.endsAt or ''}"

                alert_stmt = select(Alert).where(
                    Alert.tenant_id == tenant_id,
                    Alert.fingerprint == fp,
                )
                existing = (await session.execute(alert_stmt)).scalar_one_or_none()

                if existing is None:
                    alert = Alert(
                        tenant_id=tenant_id,
                        incident_id=incident.id,
                        fingerprint=fp,
                        alertname=alertname,
                        status=item.status,
                        service=service,
                        environment=env,
                        severity=sev,
                        instance=instance,
                        pod=pod,
                        labels=dict(item.labels),
                        annotations=dict(item.annotations),
                        starts_at=starts_at,
                        ends_at=ends_at,
                        generator_url=item.generatorURL or "",
                        last_event_key=event_key,
                    )
                    session.add(alert)
                    new_or_updated_alerts += 1
                    if item.status == "firing":
                        any_new_firing = True
                else:
                    # 幂等去重：相同事件键（同 fingerprint + status + startsAt/endsAt）直接跳过
                    if existing.last_event_key == event_key and existing.status == item.status:
                        continue
                    prev_status = existing.status
                    existing.incident_id = incident.id
                    existing.status = item.status
                    existing.service = service or existing.service
                    existing.environment = env or existing.environment
                    existing.severity = sev or existing.severity
                    existing.instance = instance or existing.instance
                    existing.pod = pod or existing.pod
                    existing.labels = dict(item.labels)
                    existing.annotations = dict(item.annotations)
                    existing.starts_at = starts_at or existing.starts_at
                    existing.ends_at = ends_at
                    existing.generator_url = item.generatorURL or existing.generator_url
                    existing.last_event_key = event_key
                    existing.updated_at = now
                    new_or_updated_alerts += 1
                    if item.status == "firing" and prev_status != "firing":
                        any_new_firing = True

            await session.flush()

            # 统计同组所有 Alert 的 firing/resolved 数量，判定 Incident 生命周期
            all_alerts_stmt = select(Alert).where(
                Alert.tenant_id == tenant_id,
                Alert.incident_id == incident.id,
            )
            all_alerts = list((await session.execute(all_alerts_stmt)).scalars().all())
            firing_count = sum(1 for a in all_alerts if a.status == "firing")
            resolved_count = sum(1 for a in all_alerts if a.status == "resolved")

            incident.firing_alert_count = firing_count
            incident.resolved_alert_count = resolved_count
            incident.last_updated_at = now
            incident.target_identifiable = any(
                bool(a.service or a.instance or a.pod) for a in all_alerts
            ) or common_identifiable
            if not incident.service and all_alerts:
                incident.service = next((a.service for a in all_alerts if a.service), "")
            if not incident.severity and all_alerts:
                incident.severity = next((a.severity for a in all_alerts if a.severity), "")

            outbox_created = 0
            if firing_count > 0:
                # 只要同组仍有 firing 告警，不得关闭整个 Incident
                if incident.status in ("RESOLVED", "CLOSED"):
                    incident.status = "OPEN"
                    incident.resolved_at = None
                if is_new_incident or any_new_firing:
                    outbox_created += await self._append_outbox_idempotent(
                        session=session,
                        tenant_id=tenant_id,
                        event_type="incident.firing",
                        aggregate_id=incident.id,
                        idempotency_key=(
                            f"incident.firing:{tenant_id}:{incident.id}:"
                            f"{payload.alerts[0].startsAt or ''}:{firing_count}"
                        ),
                        payload={
                            "tenant_id": tenant_id,
                            "incident_id": incident.id,
                            "alertname": incident.alertname,
                            "service": incident.service,
                            "environment": incident.environment,
                            "severity": incident.severity,
                            "status": incident.status,
                            "firing_alert_count": firing_count,
                            "target_identifiable": incident.target_identifiable,
                            "summary": incident.summary,
                        },
                    )
            elif resolved_count > 0:
                # 仅当同组全部告警均 resolved 时，将 Incident 置为 RESOLVED
                incident.status = "RESOLVED"
                incident.resolved_at = now
                if previous_incident_status != "RESOLVED":
                    outbox_created += await self._append_outbox_idempotent(
                        session=session,
                        tenant_id=tenant_id,
                        event_type="incident.resolved",
                        aggregate_id=incident.id,
                        idempotency_key=(
                            f"incident.resolved:{tenant_id}:{incident.id}:"
                            f"{payload.alerts[0].endsAt or now.isoformat()}"
                        ),
                        payload={
                            "tenant_id": tenant_id,
                            "incident_id": incident.id,
                            "alertname": incident.alertname,
                            "service": incident.service,
                            "environment": incident.environment,
                            "severity": incident.severity,
                            "status": "RESOLVED",
                            "resolved_alert_count": resolved_count,
                        },
                    )

            await session.commit()

            return IngestResult(
                incident_id=incident.id,
                tenant_id=tenant_id,
                incident_status=incident.status,
                firing_alerts=firing_count,
                resolved_alerts=resolved_count,
                new_or_updated_alerts=new_or_updated_alerts,
                outbox_events_created=outbox_created,
                deduplicated=(new_or_updated_alerts == 0),
            )
        except Exception:
            await session.rollback()
            raise

    async def _append_outbox_idempotent(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        event_type: str,
        aggregate_id: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> int:
        exists_stmt = select(OutboxEvent.id).where(
            OutboxEvent.tenant_id == tenant_id,
            OutboxEvent.idempotency_key == idempotency_key,
        )
        if (await session.execute(exists_stmt)).scalar_one_or_none() is not None:
            return 0
        event = OutboxEvent(
            tenant_id=tenant_id,
            event_type=event_type,
            aggregate_type="incident",
            aggregate_id=aggregate_id,
            idempotency_key=idempotency_key,
            payload=payload,
            status="PENDING",
        )
        session.add(event)
        return 1


alert_ingestion_service = AlertIngestionService()
