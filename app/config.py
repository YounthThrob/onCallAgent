"""配置管理模块

使用 Pydantic Settings 实现类型安全的配置管理
"""

from typing import Dict, Any, List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用配置"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # 应用配置
    app_name: str = "SuperBizAgent"
    app_version: str = "1.0.0"
    app_env: str = "development"  # development | staging | production
    allow_mock_connectors: bool = False
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = 9900

    # CORS 安全配置（生产环境严禁通配符 * 与 allow_credentials=True 同时启用）
    cors_allowed_origins: List[str] = ["http://localhost:9900", "http://127.0.0.1:9900"]
    cors_allow_credentials: bool = True

    # DashScope 配置
    dashscope_api_key: str = ""  # 默认空字符串，实际使用需从环境变量加载
    dashscope_model: str = "qwen-max"
    dashscope_embedding_model: str = "text-embedding-v4"  # v4 支持多种维度（默认 1024）

    # Milvus 配置
    milvus_host: str = "localhost"
    milvus_port: int = 19530
    milvus_timeout: int = 10000  # 毫秒

    # RAG 配置
    rag_top_k: int = 3
    rag_model: str = "qwen-max"  # 使用快速响应模型，不带扩展思考

    # 按角色模型路由与超时配置（未显式设置时回退到 dashscope_model）
    planner_model: str = ""
    executor_model: str = ""
    reporter_model: str = ""
    llm_request_timeout: float = 60.0
    llm_max_retries: int = 2
    aiops_max_tool_rounds: int = 4
    mcp_tools_cache_ttl: float = 60.0

    # 文档分块配置
    chunk_max_size: int = 800
    chunk_overlap: int = 100

    # MCP 服务配置（transport: stdio | sse | streamable-http）
    # 腾讯云托管 MCP 的 URL 通常含 /sse/，需使用 sse；本地 FastMCP 使用 streamable-http
    mcp_cls_transport: str = "streamable-http"
    mcp_cls_url: str = "http://localhost:8003/mcp"
    mcp_monitor_transport: str = "streamable-http"
    mcp_monitor_url: str = "http://localhost:8004/mcp"

    # Prometheus
    prometheus_base_url: str = "http://127.0.0.1:9090"
    prometheus_request_timeout: float = 10.0

    # PostgreSQL 业务主库配置（v2.0 事实源）
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/oncall"
    database_echo: bool = False
    webhook_max_payload_bytes: int = 1024 * 1024  # 1MB

    # RabbitMQ 与通知链路配置
    rabbitmq_url: str = "amqp://guest:guest@localhost:5672/"
    outbox_poll_interval_seconds: float = 0.5
    outbox_batch_size: int = 50
    notification_max_retries: int = 3
    notification_retry_base_delay: float = 1.0
    feishu_request_timeout: float = 10.0

    # v2 统一认证配置（生产环境必须通过环境变量覆写强随机密钥）
    auth_jwt_secret: str = "dev-only-change-me-in-production"
    auth_jwt_expire_seconds: int = 3600
    contact_encryption_key: str = ""  # Fernet 密钥，未设置时由 auth_jwt_secret 派生（生产应显式配置）

    @property
    def mcp_servers(self) -> Dict[str, Dict[str, Any]]:
        """获取完整的 MCP 服务器配置"""
        return {
            "cls": {
                "transport": self.mcp_cls_transport,
                "url": self.mcp_cls_url,
            },
            "monitor": {
                "transport": self.mcp_monitor_transport,
                "url": self.mcp_monitor_url,
            }
        }


# 全局配置实例
config = Settings()
