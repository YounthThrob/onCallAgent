"""真实腾讯云 CLS 只读日志检索适配器（授权 Topic 边界、行数上限与敏感字段脱敏）"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable, Optional

from app.adapters.prometheus import TelemetryResult
from app.core.secrets import TencentCLSCredentials
from app.utils.logger import mask_sensitive_text


class TencentCLSAdapter:
    """租户独立的腾讯云 CLS 只读检索适配器"""

    MAX_LIMIT = 200

    def __init__(
        self,
        credentials: TencentCLSCredentials,
        *,
        timeout: float = 15.0,
        sdk_search_fn: Optional[Callable[[dict[str, Any]], dict[str, Any]]] = None,
    ):
        self.credentials = credentials
        self.timeout = timeout
        self._sdk_search_fn = sdk_search_fn

    def _default_sdk_search(self, req_params: dict[str, Any]) -> dict[str, Any]:
        """调用真实腾讯云 CLS Python SDK（同步调用，外层以 asyncio.to_thread 隔离）。"""
        from tencentcloud.cls.v20201016 import cls_client, models
        from tencentcloud.common import credential

        cred = credential.Credential(self.credentials.secret_id, self.credentials.secret_key)
        client = cls_client.ClsClient(cred, self.credentials.region)
        req = models.SearchLogRequest()
        req.from_json_string(json.dumps(req_params))
        resp = client.SearchLog(req)
        return json.loads(resp.to_json_string())

    async def search_logs(
        self,
        *,
        topic_id: str,
        authorized_topic_id: str,
        logset_id: str = "",
        start_time_ms: int,
        end_time_ms: int,
        query: str = "",
        limit: int = 100,
    ) -> TelemetryResult:
        """在严格校验授权 Topic 边界后执行只读日志检索并脱敏输出。"""
        t0 = time.monotonic()
        source_name = f"cls://{self.credentials.region}/{topic_id}"

        # 严格校验 topic_id 必须等于 Service Registry 授权的 Topic
        if not authorized_topic_id or topic_id != authorized_topic_id:
            return TelemetryResult(
                source_type="tencent_cls",
                source_name=source_name,
                collection_status="FAILED",
                query_parameters={
                    "region": self.credentials.region,
                    "logset_id": logset_id,
                    "topic_id": topic_id,
                    "query": query,
                },
                time_range={"start_ms": start_time_ms, "end_ms": end_time_ms},
                summary="拒绝访问未授权的 CLS Topic",
                data=[],
                took_ms=0,
                error="unauthorized_cls_topic",
            )

        effective_limit = max(1, min(int(limit), self.MAX_LIMIT))
        req_params = {
            "TopicId": topic_id,
            "From": int(start_time_ms),
            "To": int(end_time_ms),
            "Query": query or "*",
            "Limit": effective_limit,
        }

        search_fn = self._sdk_search_fn or self._default_sdk_search

        try:
            raw_resp = await asyncio.wait_for(
                asyncio.to_thread(search_fn, req_params),
                timeout=self.timeout,
            )
            raw_results = raw_resp.get("Results") or []
            masked_logs: list[dict[str, Any]] = []
            for entry in raw_results[:effective_limit]:
                log_json = entry.get("LogJson", "")
                masked_content = mask_sensitive_text(str(log_json))
                masked_logs.append(
                    {
                        "timestamp": entry.get("Time"),
                        "source": entry.get("Source", ""),
                        "content": masked_content,
                    }
                )

            took = int((time.monotonic() - t0) * 1000)
            return TelemetryResult(
                source_type="tencent_cls",
                source_name=source_name,
                collection_status="SUCCESS",
                query_parameters={
                    "region": self.credentials.region,
                    "logset_id": logset_id,
                    "topic_id": topic_id,
                    "query": query or "*",
                    "limit": effective_limit,
                },
                time_range={"start_ms": start_time_ms, "end_ms": end_time_ms},
                summary=f"CLS 检索成功，返回 {len(masked_logs)} 条脱敏日志（上限 {effective_limit}）",
                data=masked_logs,
                took_ms=took,
            )
        except asyncio.TimeoutError:
            return TelemetryResult(
                source_type="tencent_cls",
                source_name=source_name,
                collection_status="TIMEOUT",
                query_parameters={
                    "region": self.credentials.region,
                    "topic_id": topic_id,
                    "query": query,
                },
                time_range={"start_ms": start_time_ms, "end_ms": end_time_ms},
                summary="腾讯云 CLS 日志检索超时",
                data=[],
                took_ms=int((time.monotonic() - t0) * 1000),
                error="timeout",
            )
        except Exception as exc:
            err_str = str(exc)
            status = "RATE_LIMITED" if "RequestLimitExceeded" in err_str else "FAILED"
            return TelemetryResult(
                source_type="tencent_cls",
                source_name=source_name,
                collection_status=status,
                query_parameters={
                    "region": self.credentials.region,
                    "topic_id": topic_id,
                    "query": query,
                },
                time_range={"start_ms": start_time_ms, "end_ms": end_time_ms},
                summary=f"腾讯云 CLS 检索失败 ({status})",
                data=[],
                took_ms=int((time.monotonic() - t0) * 1000),
                error=mask_sensitive_text(err_str)[:300],
            )
