"""真实 Prometheus 只读 Query API 适配器（query / query_range + 超时与时间跨度上限）"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from app.core.secrets import PrometheusCredentials


@dataclass
class TelemetryResult:
    """统一的只读遥测查询结构化结果（可直接转为 Evidence）。"""

    source_type: str  # prometheus | tencent_cls
    source_name: str
    collection_status: str  # SUCCESS | FAILED | TIMEOUT | RATE_LIMITED
    query_parameters: dict[str, Any]
    time_range: dict[str, Any]
    summary: str
    data: Any
    took_ms: int
    error: Optional[str] = None


class PrometheusQueryAdapter:
    """租户独立的真实 Prometheus 只读查询适配器"""

    MAX_RANGE_SECONDS = 24 * 3600  # 单次最大查询跨度 24 小时

    def __init__(self, credentials: PrometheusCredentials, timeout: float = 10.0):
        self.credentials = credentials
        self.timeout = timeout

    def _build_auth_headers(self) -> tuple[dict[str, str], Optional[tuple[str, str]]]:
        headers: dict[str, str] = {}
        basic_auth: Optional[tuple[str, str]] = None
        if self.credentials.bearer_token:
            headers["Authorization"] = f"Bearer {self.credentials.bearer_token}"
        elif self.credentials.username:
            basic_auth = (self.credentials.username, self.credentials.password or "")
        return headers, basic_auth

    async def query_instant(self, promql: str, at_timestamp: Optional[float] = None) -> TelemetryResult:
        t0 = time.monotonic()
        base = self.credentials.base_url.rstrip("/")
        params: dict[str, Any] = {"query": promql}
        if at_timestamp is not None:
            params["time"] = at_timestamp
        headers, auth = self._build_auth_headers()

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(f"{base}/api/v1/query", params=params, headers=headers, auth=auth)
                resp.raise_for_status()
                body = resp.json()
            took = int((time.monotonic() - t0) * 1000)
            if body.get("status") != "success":
                return TelemetryResult(
                    source_type="prometheus",
                    source_name=base,
                    collection_status="FAILED",
                    query_parameters={"promql": promql},
                    time_range={"at": at_timestamp},
                    summary=f"Prometheus 返回非成功状态: {body.get('error', 'unknown')}",
                    data={},
                    took_ms=took,
                    error=str(body.get("error") or "non-success"),
                )
            series = body.get("data", {}).get("result", [])
            return TelemetryResult(
                source_type="prometheus",
                source_name=base,
                collection_status="SUCCESS",
                query_parameters={"promql": promql},
                time_range={"at": at_timestamp},
                summary=f"瞬时查询成功，返回 {len(series)} 条时间序列",
                data=series,
                took_ms=took,
            )
        except httpx.TimeoutException as exc:
            return TelemetryResult(
                source_type="prometheus",
                source_name=base,
                collection_status="TIMEOUT",
                query_parameters={"promql": promql},
                time_range={"at": at_timestamp},
                summary="Prometheus 瞬时查询超时",
                data={},
                took_ms=int((time.monotonic() - t0) * 1000),
                error=str(exc),
            )
        except Exception as exc:
            return TelemetryResult(
                source_type="prometheus",
                source_name=base,
                collection_status="FAILED",
                query_parameters={"promql": promql},
                time_range={"at": at_timestamp},
                summary=f"Prometheus 瞬时查询失败: {type(exc).__name__}",
                data={},
                took_ms=int((time.monotonic() - t0) * 1000),
                error=str(exc),
            )

    async def query_range(
        self,
        promql: str,
        *,
        start: float,
        end: float,
        step: str = "60s",
    ) -> TelemetryResult:
        t0 = time.monotonic()
        base = self.credentials.base_url.rstrip("/")
        if end <= start:
            return TelemetryResult(
                source_type="prometheus",
                source_name=base,
                collection_status="FAILED",
                query_parameters={"promql": promql, "step": step},
                time_range={"start": start, "end": end},
                summary="查询时间范围非法（end <= start）",
                data={},
                took_ms=0,
                error="invalid_time_range",
            )
        if (end - start) > self.MAX_RANGE_SECONDS:
            return TelemetryResult(
                source_type="prometheus",
                source_name=base,
                collection_status="FAILED",
                query_parameters={"promql": promql, "step": step},
                time_range={"start": start, "end": end},
                summary=f"查询跨度超过上限 ({self.MAX_RANGE_SECONDS}s)",
                data={},
                took_ms=0,
                error="time_range_exceeds_limit",
            )

        headers, auth = self._build_auth_headers()
        params = {"query": promql, "start": start, "end": end, "step": step}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(
                    f"{base}/api/v1/query_range", params=params, headers=headers, auth=auth
                )
                resp.raise_for_status()
                body = resp.json()
            took = int((time.monotonic() - t0) * 1000)
            if body.get("status") != "success":
                return TelemetryResult(
                    source_type="prometheus",
                    source_name=base,
                    collection_status="FAILED",
                    query_parameters={"promql": promql, "step": step},
                    time_range={"start": start, "end": end},
                    summary=f"Prometheus 区间查询失败: {body.get('error', 'unknown')}",
                    data={},
                    took_ms=took,
                    error=str(body.get("error") or "non-success"),
                )
            series = body.get("data", {}).get("result", [])
            return TelemetryResult(
                source_type="prometheus",
                source_name=base,
                collection_status="SUCCESS",
                query_parameters={"promql": promql, "step": step},
                time_range={"start": start, "end": end},
                summary=f"区间查询成功，返回 {len(series)} 条趋势序列",
                data=series,
                took_ms=took,
            )
        except httpx.TimeoutException as exc:
            return TelemetryResult(
                source_type="prometheus",
                source_name=base,
                collection_status="TIMEOUT",
                query_parameters={"promql": promql, "step": step},
                time_range={"start": start, "end": end},
                summary="Prometheus 区间查询超时",
                data={},
                took_ms=int((time.monotonic() - t0) * 1000),
                error=str(exc),
            )
        except Exception as exc:
            return TelemetryResult(
                source_type="prometheus",
                source_name=base,
                collection_status="FAILED",
                query_parameters={"promql": promql, "step": step},
                time_range={"start": start, "end": end},
                summary=f"Prometheus 区间查询失败: {type(exc).__name__}",
                data={},
                took_ms=int((time.monotonic() - t0) * 1000),
                error=str(exc),
            )

    async def health_check(self) -> tuple[bool, str]:
        base = self.credentials.base_url.rstrip("/")
        headers, auth = self._build_auth_headers()
        try:
            async with httpx.AsyncClient(timeout=min(self.timeout, 3.0)) as client:
                resp = await client.get(f"{base}/-/ready", headers=headers, auth=auth)
                if resp.status_code == 200:
                    return True, "Prometheus ready"
                return False, f"Prometheus HTTP {resp.status_code}"
        except Exception as exc:
            return False, f"Prometheus unreachable: {type(exc).__name__}"
