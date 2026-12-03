"""系统自身 Prometheus 业务指标定义与 /metrics 路由（PRD §21.1）"""

from __future__ import annotations

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest

REGISTRY = CollectorRegistry()

WEBHOOK_REQUESTS_TOTAL = Counter(
    "oncall_webhook_requests_total",
    "Total Alertmanager webhook requests received",
    ["tenant_id", "outcome"],
    registry=REGISTRY,
)

NOTIFICATION_DELIVERIES_TOTAL = Counter(
    "oncall_notification_deliveries_total",
    "Notification delivery outcomes by channel",
    ["tenant_id", "channel", "status"],
    registry=REGISTRY,
)

DIAGNOSIS_RUNS_TOTAL = Counter(
    "oncall_diagnosis_runs_total",
    "Diagnosis runs completed by final status",
    ["tenant_id", "status"],
    registry=REGISTRY,
)

DIAGNOSIS_DURATION_SECONDS = Histogram(
    "oncall_diagnosis_duration_seconds",
    "End-to-end diagnosis workflow duration in seconds",
    ["tenant_id"],
    registry=REGISTRY,
)

LLM_TOKENS_TOTAL = Counter(
    "oncall_llm_tokens_total",
    "Total LLM tokens consumed by role",
    ["tenant_id", "role", "token_type"],
    registry=REGISTRY,
)

OUTBOX_BACKLOG_GAUGE = Gauge(
    "oncall_outbox_pending_events",
    "Current pending outbox events waiting for relay",
    registry=REGISTRY,
)

UNNOTIFIED_ALERTS_DISCREPANCY = Gauge(
    "oncall_unnotified_alerts_discrepancy",
    "Alerts persisted without raw notification record",
    registry=REGISTRY,
)

metrics_router = APIRouter()


@metrics_router.get("/metrics")
async def prometheus_metrics() -> Response:
    """暴露标准 Prometheus 文本格式指标。"""
    payload = generate_latest(REGISTRY)
    return Response(content=payload, media_type=CONTENT_TYPE_LATEST)
