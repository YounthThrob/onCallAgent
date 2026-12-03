"""Alertmanager Webhook 接入网关路由（零 LLM/Milvus/MCP 依赖）"""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import config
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
