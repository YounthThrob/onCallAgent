"""核心业务 ORM 模型（M1：多租户、告警、Incident 与 Outbox）

所有租户级实体强制携带 tenant_id，并通过数据库唯一约束保障幂等。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid.uuid4())


class Tenant(Base):
    """租户实体"""

    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class TenantIntegration(Base):
    """租户外部接入配置（Alertmanager Webhook integration_key 及鉴权凭证）"""

    __tablename__ = "tenant_integrations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    integration_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="alertmanager"
    )
    integration_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    # 鉴权 Token 或 HMAC 签名密钥（生产环境应结合 Secret Manager 或密文存储）
    webhook_secret: Mapped[str] = mapped_column(String(256), nullable=False)
    auth_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="bearer"
    )  # bearer | hmac-sha256
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    extra_config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class Incident(Base):
    """事件聚合实体（按 tenant_id + alertmanager_group_key 聚合）"""

    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "alertmanager_group_key",
            name="uq_incidents_tenant_group_key",
        ),
        Index("ix_incidents_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alertmanager_group_key: Mapped[str] = mapped_column(String(256), nullable=False)
    # OPEN -> INVESTIGATING -> RESOLVED -> CLOSED
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    alertname: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    service: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    environment: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    target_identifiable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    group_labels: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    common_labels: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    firing_alert_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resolved_alert_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_fired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    alerts: Mapped[list["Alert"]] = relationship(
        "Alert", back_populates="incident", cascade="all, delete-orphan"
    )


class Alert(Base):
    """单条告警实体（按 tenant_id + fingerprint 唯一去重）"""

    __tablename__ = "alerts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "fingerprint", name="uq_alerts_tenant_fingerprint"),
        Index("ix_alerts_tenant_incident", "tenant_id", "incident_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    alertname: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="firing")  # firing | resolved
    service: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    environment: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    instance: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    pod: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    labels: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    annotations: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    starts_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    generator_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_event_key: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    incident: Mapped["Incident"] = relationship("Incident", back_populates="alerts")


class OutboxEvent(Base):
    """事务性发件箱事件（与告警/Incident 在同一事务落库，保障零丢失）"""

    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_outbox_tenant_idempotency"),
        Index("ix_outbox_status_created", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(64), nullable=False, default="incident")
    aggregate_id: Mapped[str] = mapped_column(String(36), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(512), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING"
    )  # PENDING | PUBLISHED | FAILED
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class Notification(Base):
    """通知投递记录（按 tenant_id + event_id + channel 唯一幂等）"""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "event_id",
            "channel",
            name="uq_notifications_tenant_event_channel",
        ),
        Index("ix_notifications_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    notification_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="RAW_ALERT"
    )  # RAW_ALERT | RESOLVED | DIAGNOSIS_REPORT
    channel: Mapped[str] = mapped_column(
        String(32), nullable=False, default="feishu"
    )  # feishu | sms | vms
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING"
    )  # PENDING | SENT | FAILED | DLQ | SKIPPED_UNAVAILABLE
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    target_summary: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    """安全与配置变更审计日志（所有租户变更与跨租户拦截均落库）"""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False, default="anonymous")
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, default="ALLOWED")  # ALLOWED | DENIED
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ServiceMapping(Base):
    """轻量服务目录映射（Service Registry Lite）：精准映射服务与 Prometheus/CLS 数据源"""

    __tablename__ = "service_mappings"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "service_name",
            "environment",
            name="uq_service_mappings_tenant_svc_env",
        ),
        Index("ix_service_mappings_tenant_enabled", "tenant_id", "enabled"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    service_name: Mapped[str] = mapped_column(String(128), nullable=False)
    environment: Mapped[str] = mapped_column(String(64), nullable=False, default="production")
    prometheus_label_selectors: Mapped[dict[str, str]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    cls_region: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    cls_logset_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    cls_topic_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    cls_query_template: Mapped[str] = mapped_column(Text, nullable=False, default="")
    contact_group_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


ACTIVE_DIAGNOSIS_STATUSES = (
    "PENDING",
    "COLLECTING_CONTEXT",
    "PLANNING",
    "EXECUTING",
    "VALIDATING",
    "GENERATING_REPORT",
)


class DiagnosisRun(Base):
    """自动化诊断运行实例（持久化状态机）"""

    __tablename__ = "diagnosis_runs"
    __table_args__ = (
        Index("ix_diagnosis_runs_tenant_status", "tenant_id", "status"),
        Index("ix_diagnosis_runs_tenant_incident", "tenant_id", "incident_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    service_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    workflow_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v2.0")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    degraded_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default=_new_uuid)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tool_call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    agent_step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class DiagnosisStep(Base):
    """诊断状态机阶段/步骤执行事件记录"""

    __tablename__ = "diagnosis_steps"
    __table_args__ = (Index("ix_diagnosis_steps_run_seq", "run_id", "seq"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("diagnosis_runs.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    stage: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="COMPLETED")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Evidence(Base):
    """结构化真实证据对象（所有工具/数据源采集均落库并分配唯一 Evidence ID）"""

    __tablename__ = "evidence"
    __table_args__ = (Index("ix_evidence_tenant_run", "tenant_id", "run_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("diagnosis_runs.id", ondelete="CASCADE"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_name: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    query_parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    time_range: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    collection_status: Mapped[str] = mapped_column(String(32), nullable=False, default="SUCCESS")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    raw_result_reference: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class ToolInvocation(Base):
    """Tool Gateway 全量工具调用审计记录（含允许与拒绝拦截）"""

    __tablename__ = "tool_invocations"
    __table_args__ = (Index("ix_tool_invocations_tenant_run", "tenant_id", "run_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("diagnosis_runs.id", ondelete="CASCADE"), nullable=False
    )
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    arguments_masked: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)  # ALLOWED | DENIED
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # SUCCESS | FAILED | DENIED
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class DiagnosisReport(Base):
    """经 EvidenceValidator 校验的持久化结构化诊断报告"""

    __tablename__ = "diagnosis_reports"
    __table_args__ = (Index("ix_diagnosis_reports_tenant_run", "tenant_id", "run_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("diagnosis_runs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    structured_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    markdown_content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cited_evidence_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    validation_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    validation_warnings: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class KnowledgeDocument(Base):
    """租户隔离的知识库文档生命周期与异步索引状态"""

    __tablename__ = "knowledge_documents"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "filename",
            "content_hash",
            name="uq_knowledge_docs_tenant_file_hash",
        ),
        Index("ix_knowledge_docs_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(256), nullable=False)
    service_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # PENDING -> INDEXING -> READY | FAILED
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class ContactGroup(Base):
    """租户静态值班联系人组（手机号加密落库、接口与日志默认脱敏）"""

    __tablename__ = "contact_groups"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_contact_groups_tenant_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # Fernet 加密后的手机号 JSON 列表密文
    phone_numbers_encrypted: Mapped[str] = mapped_column(Text, nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    escalation_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
