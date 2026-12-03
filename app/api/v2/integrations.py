"""Alertmanager Webhook 接入网关路由（零 LLM/Milvus/MCP 依赖）"""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.factory import telemetry_adapter_factory
from app.config import config
from app.core.auth import Principal, get_current_principal
from app.core.milvus_client import milvus_manager
from app.db.models import TenantIntegration
from app.db.session import get_db_session
from app.models.alertmanager import AlertmanagerWebhookPayload, WebhookIngestResponse
from app.services.alert_ingestion_service import (
    IntegrationNotFoundError,
    WebhookAuthError,
    alert_ingestion_service,
)

router = APIRouter()


@router.post(
    "/integrations/alertmanager/{integration_key}",
    response_model=WebhookIngestResponse,
    status_code=202,
)
async def receive_alertmanager_webhook(
    integration_key: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    authorization: Optional[str] = Header(default=None),
    x_webhook_token: Optional[str] = Header(default=None),
    x_webhook_signature: Optional[str] = Header(default=None),
) -> WebhookIngestResponse:
    """接收租户独立的 Alertmanager Webhook 推送。

    严格遵守：
    1. 校验请求体大小，防止大包打垮网关；
    2. 按 integration_key 识别租户并验证 Token/HMAC 签名；
    3. 单事务落库 Alert/Incident/Outbox，事务失败返回非 2xx；
    4. 请求内绝不执行通知发送或 AI 诊断。
    """
    raw_body = await request.body()
    if len(raw_body) > config.webhook_max_payload_bytes:
        raise HTTPException(status_code=413, detail="Webhook payload 超过最大限制")

    try:
        raw_json = json.loads(raw_body.decode("utf-8"))
        payload = AlertmanagerWebhookPayload.model_validate(raw_json)
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=f"无效的 Alertmanager Payload: {exc}") from exc

    try:
        result = await alert_ingestion_service.ingest_alertmanager_webhook(
            session=session,
            integration_key=integration_key,
            payload=payload,
            raw_body=raw_body,
            authorization=authorization,
            webhook_token=x_webhook_token,
            webhook_signature=x_webhook_signature,
        )
    except IntegrationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WebhookAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"告警持久化失败: {exc}") from exc

    return WebhookIngestResponse(
        incident_id=result.incident_id,
        tenant_id=result.tenant_id,
        incident_status=result.incident_status,
        firing_alerts=result.firing_alerts,
        resolved_alerts=result.resolved_alerts,
        new_or_updated_alerts=result.new_or_updated_alerts,
        outbox_events_created=result.outbox_events_created,
        deduplicated=result.deduplicated,
    )


@router.get("/integrations/health")
async def get_tenant_integrations_health(
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """聚合当前租户 Prometheus、CLS、Milvus 与 LLM 配置的真实健康状态。"""
    stmt = select(TenantIntegration).where(
        TenantIntegration.tenant_id == principal.tenant_id,
        TenantIntegration.enabled.is_(True),
    )
    integrations = list((await session.execute(stmt)).scalars().all())
    by_type = {item.integration_type: item for item in integrations}

    # 1. Prometheus 探活
    if "prometheus" in by_type:
        prom_adapter = telemetry_adapter_factory.build_prometheus(by_type["prometheus"].extra_config)
        ok, msg = await prom_adapter.health_check()
        prom_status = {"status": "healthy" if ok else "unhealthy", "message": msg}
    else:
        prom_status = {"status": "unconfigured", "message": "租户未配置独立 Prometheus 数据源"}

    # 2. 腾讯云 CLS 凭证就绪检查
    if "tencent_cls" in by_type:
        cls_adapter = telemetry_adapter_factory.build_tencent_cls(by_type["tencent_cls"].extra_config)
        has_creds = bool(cls_adapter.credentials.secret_id and cls_adapter.credentials.secret_key)
        cls_status = {
            "status": "configured" if has_creds else "unhealthy",
            "region": cls_adapter.credentials.region,
            "message": "CLS 只读凭证已配置" if has_creds else "缺少 CLS SecretId/SecretKey",
        }
    else:
        cls_status = {"status": "unconfigured", "message": "租户未配置腾讯云 CLS 数据源"}

    # 3. Milvus 探活
    milvus_ok = milvus_manager.health_check()
    milvus_status = {
        "status": "healthy" if milvus_ok else "unhealthy",
        "message": "Milvus 连接正常" if milvus_ok else "Milvus 不可用",
    }

    # 4. LLM Key 配置状态
    llm_ok = bool(config.dashscope_api_key and config.dashscope_api_key != "your-api-key-here")
    llm_status = {
        "status": "configured" if llm_ok else "unconfigured",
        "message": "LLM API Key 已配置" if llm_ok else "未配置 DASHSCOPE_API_KEY",
    }

    return {
        "tenant_id": principal.tenant_id,
        "integrations": {
            "prometheus": prom_status,
            "tencent_cls": cls_status,
            "milvus": milvus_status,
            "llm": llm_status,
        },
    }
