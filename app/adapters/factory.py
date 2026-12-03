"""遥测适配器工厂与生产环境禁 Mock 启动守卫"""

from __future__ import annotations

from typing import Any

from app.adapters.prometheus import PrometheusQueryAdapter
from app.adapters.tencent_cls import TencentCLSAdapter
from app.config import config
from app.core.secrets import PrometheusCredentials, TencentCLSCredentials, secret_resolver

_LOCAL_MOCK_PORTS = (":8003", ":8004")


def assert_no_mock_connectors_in_production(
    *,
    app_env: str | None = None,
    allow_mock: bool | None = None,
    mcp_cls_url: str | None = None,
    mcp_monitor_url: str | None = None,
) -> None:
    """生产模式（APP_ENV=production）启动自检：严禁加载 Mock Connector 或本地 Mock MCP。"""
    env = (app_env if app_env is not None else config.app_env).strip().lower()
    if env != "production":
        return

    mock_enabled = allow_mock if allow_mock is not None else config.allow_mock_connectors
    if mock_enabled:
        raise RuntimeError("生产环境 (APP_ENV=production) 严禁启用 ALLOW_MOCK_CONNECTORS=true")

    cls_url = (mcp_cls_url if mcp_cls_url is not None else config.mcp_cls_url).lower()
    mon_url = (mcp_monitor_url if mcp_monitor_url is not None else config.mcp_monitor_url).lower()
    for url in (cls_url, mon_url):
        if ("localhost" in url or "127.0.0.1" in url) and any(p in url for p in _LOCAL_MOCK_PORTS):
            raise RuntimeError(
                f"生产环境 (APP_ENV=production) 检测到本地 Mock MCP 地址 ({url})，拒绝启动"
            )


class TelemetryAdapterFactory:
    """按租户集成配置构建只读 Prometheus / 腾讯云 CLS 适配器。"""

    def build_prometheus(self, extra_config: dict[str, Any]) -> PrometheusQueryAdapter:
        assert_no_mock_connectors_in_production()
        creds = PrometheusCredentials(
            base_url=str(extra_config.get("base_url") or config.prometheus_base_url),
            bearer_token=secret_resolver.resolve(extra_config.get("bearer_token_ref")) or None,
            username=secret_resolver.resolve(extra_config.get("username_ref")) or None,
            password=secret_resolver.resolve(extra_config.get("password_ref")) or None,
        )
        return PrometheusQueryAdapter(creds, timeout=config.prometheus_request_timeout)

    def build_tencent_cls(self, extra_config: dict[str, Any]) -> TencentCLSAdapter:
        assert_no_mock_connectors_in_production()
        creds = TencentCLSCredentials(
            secret_id=secret_resolver.resolve(extra_config.get("secret_id_ref")),
            secret_key=secret_resolver.resolve(extra_config.get("secret_key_ref")),
            region=str(extra_config.get("region") or "ap-beijing"),
        )
        return TencentCLSAdapter(creds)


telemetry_adapter_factory = TelemetryAdapterFactory()
