"""Alertmanager Webhook 请求与响应 Pydantic v2 模型"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class AlertmanagerAlertItem(BaseModel):
    """Alertmanager Webhook 中的单条告警对象"""

    model_config = ConfigDict(extra="ignore")

    status: Literal["firing", "resolved"]
    labels: dict[str, Any] = Field(default_factory=dict)
    annotations: dict[str, Any] = Field(default_factory=dict)
    startsAt: Optional[str] = None
    endsAt: Optional[str] = None
    generatorURL: Optional[str] = ""
    fingerprint: Optional[str] = None


class AlertmanagerWebhookPayload(BaseModel):
    """Alertmanager 标准 Webhook Payload"""

    model_config = ConfigDict(extra="ignore")

    version: Optional[str] = "4"
    groupKey: str = Field(..., min_length=1, description="Alertmanager 分组键")
    status: Literal["firing", "resolved"]
    receiver: Optional[str] = ""
    groupLabels: dict[str, Any] = Field(default_factory=dict)
    commonLabels: dict[str, Any] = Field(default_factory=dict)
    commonAnnotations: dict[str, Any] = Field(default_factory=dict)
    externalURL: Optional[str] = ""
    alerts: list[AlertmanagerAlertItem] = Field(..., min_length=1)


class WebhookIngestResponse(BaseModel):
    """Alertmanager Webhook 接入响应"""

    incident_id: str
    tenant_id: str
    incident_status: str
    firing_alerts: int
    resolved_alerts: int
    new_or_updated_alerts: int
    outbox_events_created: int
    deduplicated: bool
