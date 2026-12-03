"""M0 Change 1: harden-runtime-security-baseline 单元测试"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.milvus_client import MilvusClientManager
from app.main import app
from app.utils.logger import mask_sensitive_text


def test_index_directory_endpoint_removed():
    """POST /api/index_directory 必须不可访问（返回 404）。"""
    with patch("app.main.milvus_manager.connect", side_effect=RuntimeError("no milvus")):
        with TestClient(app) as client:
            resp = client.post("/api/index_directory", params={"directory_path": "/etc"})
            assert resp.status_code == 404


def test_milvus_dim_mismatch_never_drops_collection():
    """检测到向量维度不匹配时必须抛出 RuntimeError 且绝不调用 drop_collection。"""
    mgr = MilvusClientManager()

    fake_field = SimpleNamespace(name="vector", params={"dim": 768})
    fake_collection = MagicMock()
    fake_collection.schema = SimpleNamespace(fields=[fake_field])

    with (
        patch("app.core.milvus_client.connections.connect"),
        patch("app.core.milvus_client.MilvusClient"),
        patch("app.core.milvus_client.utility.has_collection", return_value=True),
        patch("app.core.milvus_client.Collection", return_value=fake_collection),
        patch("app.core.milvus_client.utility.drop_collection") as mock_drop,
    ):
        with pytest.raises(RuntimeError, match="向量维度不匹配"):
            mgr.connect()
        mock_drop.assert_not_called()


def test_sensitive_log_masking():
    """日志脱敏应掩码 Bearer Token、sk- 密钥、api_key 参数及手机号。"""
    raw = "Authorization: Bearer eyJhbGciOi.abc.def api_key=my_secret_123 sk-abcdef123456 手机 13812345678"
    masked = mask_sensitive_text(raw)
    assert "eyJhbGciOi" not in masked
    assert "my_secret_123" not in masked
    assert "sk-abcdef123456" not in masked
    assert "13812345678" not in masked
    assert "138****5678" in masked


def test_cors_does_not_allow_wildcard_with_credentials():
    """默认 CORS 配置不得同时启用 '*' 与 allow_credentials=True。"""
    cors_mw = [m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware"]
    assert len(cors_mw) == 1
    opts = cors_mw[0].kwargs
    if "*" in opts.get("allow_origins", []):
        assert opts.get("allow_credentials") is False
