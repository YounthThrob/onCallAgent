"""M0 Change 5: unify-llm-factory-and-mcp-degradation 单元测试"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agent.mcp_client import clear_mcp_tools_cache, get_cached_mcp_tools_safe
from app.core.llm_factory import LLMFactory
from app.tools.query_metrics_alerts import query_prometheus_alerts


def test_llm_factory_role_routing(monkeypatch):
    """LLMFactory 应按角色路由到各自配置的模型名称。"""
    monkeypatch.setattr("app.core.llm_factory.config.dashscope_model", "qwen-max")
    monkeypatch.setattr("app.core.llm_factory.config.planner_model", "qwen-max-latest")
    monkeypatch.setattr("app.core.llm_factory.config.executor_model", "qwen-plus")
    monkeypatch.setattr("app.core.llm_factory.config.reporter_model", "")

    assert LLMFactory.resolve_model_name("planner") == "qwen-max-latest"
    assert LLMFactory.resolve_model_name("executor") == "qwen-plus"
    assert LLMFactory.resolve_model_name("reporter") == "qwen-max"


@pytest.mark.asyncio
async def test_mcp_tools_cache_and_safe_degradation():
    """MCP 正常时应命中缓存减少重复握手；MCP 不可达时应安全降级为空列表。"""
    clear_mcp_tools_cache()
    fake_client = MagicMock()
    fake_tool = MagicMock(name="mock_mcp_tool")

    with (
        patch("app.agent.mcp_client.get_mcp_client_with_retry", AsyncMock(return_value=fake_client)),
        patch("app.agent.mcp_client.load_mcp_tools_safe", AsyncMock(return_value=([fake_tool], None))) as mock_load,
    ):
        tools1, err1 = await get_cached_mcp_tools_safe(ttl_seconds=60)
        tools2, err2 = await get_cached_mcp_tools_safe(ttl_seconds=60)
        assert err1 is None and err2 is None
        assert len(tools1) == 1 and len(tools2) == 1
        assert mock_load.await_count == 1  # 第二次命中缓存

    # 模拟 MCP 不可达降级
    clear_mcp_tools_cache()
    with (
        patch("app.agent.mcp_client.get_mcp_client_with_retry", AsyncMock(return_value=fake_client)),
        patch("app.agent.mcp_client.load_mcp_tools_safe", AsyncMock(return_value=([], "Connection refused"))),
    ):
        tools, err = await get_cached_mcp_tools_safe(ttl_seconds=60)
        assert tools == []
        assert err == "Connection refused"


@pytest.mark.asyncio
async def test_query_prometheus_alerts_is_async_and_formats_output():
    """query_prometheus_alerts 应支持异步调用并返回结构化告警 JSON。"""
    payload = {
        "status": "success",
        "data": {
            "alerts": [
                {
                    "labels": {"alertname": "HighCPU", "severity": "critical", "instance": "10.0.0.1:9100"},
                    "annotations": {"summary": "CPU > 90%"},
                    "state": "firing",
                    "activeAt": "2026-12-03T02:00:00Z",
                }
            ]
        },
    }

    with patch("app.tools.query_metrics_alerts.query_prometheus_alerts_api", AsyncMock(return_value=(payload, None))):
        raw = await query_prometheus_alerts.ainvoke({})
        parsed = json.loads(raw)
        assert parsed["success"] is True
        assert parsed["total"] == 1
        assert parsed["alerts"][0]["alert_name"] == "HighCPU"
