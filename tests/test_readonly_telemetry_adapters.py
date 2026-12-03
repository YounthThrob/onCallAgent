"""M2 Change 2: query-real-prometheus-and-cls-readonly 单元测试"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.adapters.factory import assert_no_mock_connectors_in_production
from app.adapters.prometheus import PrometheusQueryAdapter
from app.adapters.tencent_cls import TencentCLSAdapter
from app.core.secrets import PrometheusCredentials, TencentCLSCredentials, secret_resolver


def test_production_rejects_mock_connectors_and_local_mock_mcp():
    """APP_ENV=production 必须拒绝 ALLOW_MOCK_CONNECTORS=true 或本地 8003/8004 Mock MCP。"""
    with pytest.raises(RuntimeError, match="ALLOW_MOCK_CONNECTORS"):
        assert_no_mock_connectors_in_production(
            app_env="production",
            allow_mock=True,
            mcp_cls_url="https://cls.example.com/sse",
            mcp_monitor_url="https://mon.example.com/sse",
        )

    with pytest.raises(RuntimeError, match="Mock MCP"):
        assert_no_mock_connectors_in_production(
            app_env="production",
            allow_mock=False,
            mcp_cls_url="http://localhost:8003/mcp",
            mcp_monitor_url="https://mon.example.com/sse",
        )

    # 非生产环境允许开发调试
    assert_no_mock_connectors_in_production(
        app_env="development",
        allow_mock=True,
        mcp_cls_url="http://localhost:8003/mcp",
    )


def test_secret_resolver_reads_env_reference(monkeypatch):
    monkeypatch.setenv("TEST_PROM_TOKEN", "prom-secret-xyz")
    assert secret_resolver.resolve("env:TEST_PROM_TOKEN") == "prom-secret-xyz"


@pytest.mark.asyncio
async def test_prometheus_query_range_bounds_and_timeout_handling():
    """Prometheus 适配器应拦截超大时间跨度并返回结构化超时结果。"""
    adapter = PrometheusQueryAdapter(
        PrometheusCredentials(base_url="https://prom.tenant-a.internal", bearer_token="tok"),
        timeout=2.0,
    )

    # 超过 24 小时跨度被拦截
    too_wide = await adapter.query_range("up", start=0, end=25 * 3600)
    assert too_wide.collection_status == "FAILED"
    assert too_wide.error == "time_range_exceeds_limit"

    # 模拟网络超时返回 TIMEOUT
    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_client.get = AsyncMock(side_effect=httpx.ReadTimeout("timed out"))

    with patch("app.adapters.prometheus.httpx.AsyncClient", return_value=mock_client):
        res = await adapter.query_range("up", start=1000, end=2000)
        assert res.collection_status == "TIMEOUT"
        assert res.source_type == "prometheus"


@pytest.mark.asyncio
async def test_tencent_cls_enforces_topic_boundary_limit_and_masking():
    """CLS 适配器必须校验授权 Topic 边界、执行行数上限并对日志中敏感字段脱敏。"""
    creds = TencentCLSCredentials(secret_id="sid", secret_key="skey", region="ap-beijing")

    def fake_sdk(params):
        return {
            "Results": [
                {
                    "Time": 1700000001000,
                    "Source": "pod-1",
                    "LogJson": "ERROR user phone=13912345678 Authorization: Bearer secret_jwt_token_123",
                },
                {
                    "Time": 1700000002000,
                    "Source": "pod-1",
                    "LogJson": "ERROR api_key=sk-abcdef1234567890 failed",
                },
                {
                    "Time": 1700000003000,
                    "Source": "pod-1",
                    "LogJson": "ERROR third line beyond limit",
                },
            ]
        }

    adapter = TencentCLSAdapter(creds, sdk_search_fn=fake_sdk)

    # 未授权 Topic 必须被拒绝
    denied = await adapter.search_logs(
        topic_id="topic-other",
        authorized_topic_id="topic-authorized",
        start_time_ms=1700000000000,
        end_time_ms=1700000900000,
    )
    assert denied.collection_status == "FAILED"
    assert denied.error == "unauthorized_cls_topic"

    # 授权 Topic 成功检索，受 limit=2 限制且敏感信息脱敏
    ok = await adapter.search_logs(
        topic_id="topic-authorized",
        authorized_topic_id="topic-authorized",
        logset_id="ls-1",
        start_time_ms=1700000000000,
        end_time_ms=1700000900000,
        query="level:ERROR",
        limit=2,
    )
    assert ok.collection_status == "SUCCESS"
    assert len(ok.data) == 2
    joined = " ".join(item["content"] for item in ok.data)
    assert "13912345678" not in joined
    assert "139****5678" in joined
    assert "secret_jwt_token_123" not in joined
    assert "sk-abcdef1234567890" not in joined
