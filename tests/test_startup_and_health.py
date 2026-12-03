"""M0 Change 2: decouple-startup-and-real-health-probes 单元测试"""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.core.milvus_client import MilvusClientManager
from app.main import app
from app.services.vector_embedding_service import DashScopeEmbeddings
from app.services.vector_store_manager import VectorStoreManager


def test_lazy_init_has_no_import_or_construct_side_effects():
    """实例化 Embeddings 和 VectorStoreManager 不应触发网络连接或校验 Key。"""
    emb = DashScopeEmbeddings(api_key="", model="text-embedding-v4")
    assert emb._client is None

    vsm = VectorStoreManager()
    assert vsm.vector_store is None


def test_app_starts_and_liveness_succeeds_when_milvus_down():
    """Milvus 不可达时服务应正常启动，且 /health/live 返回 200。"""
    with patch("app.main.milvus_manager.connect", side_effect=RuntimeError("connection refused")):
        with TestClient(app) as client:
            live = client.get("/health/live")
            assert live.status_code == 200
            assert live.json()["data"]["status"] == "alive"


def test_readiness_uses_real_milvus_rpc_and_returns_503_on_disconnect():
    """/health/ready 必须通过真实 RPC 探活，Milvus 断连后返回 503。"""
    mgr = MilvusClientManager()
    mgr._client = MagicMock()

    with patch("app.core.milvus_client.utility.has_collection", side_effect=ConnectionError("lost")):
        assert mgr.health_check() is False

    with patch("app.core.milvus_client.utility.has_collection", return_value=True) as mock_rpc:
        assert mgr.health_check() is True
        mock_rpc.assert_called_once()

    with (
        patch("app.main.milvus_manager.connect", side_effect=RuntimeError("no milvus")),
        patch("app.api.health.milvus_manager.health_check", return_value=False),
    ):
        with TestClient(app) as client:
            ready = client.get("/health/ready")
            assert ready.status_code == 503
            assert ready.json()["data"]["milvus"]["status"] == "unhealthy"
            compat = client.get("/api/health")
            assert compat.status_code == 503
