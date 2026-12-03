"""FastAPI 应用入口

主应用程序，配置路由、中间件、静态文件等
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from contextlib import asynccontextmanager
import os

from app.config import config
from loguru import logger
from app.api import chat, health, file, aiops
from app.api.v2 import contact_groups as v2_contact_groups
from app.api.v2 import diagnosis_runs as v2_diagnosis_runs
from app.api.v2 import evidence as v2_evidence
from app.api.v2 import incidents as v2_incidents
from app.api.v2 import integrations as v2_integrations
from app.api.v2 import knowledge as v2_knowledge
from app.api.v2 import notifications as v2_notifications
from app.api.v2 import service_mappings as v2_service_mappings
from app.core.exceptions import register_exception_handlers
from app.core.metrics import metrics_router
from app.core.milvus_client import milvus_manager


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # 启动时执行
    logger.info("=" * 60)
    logger.info(f"🚀 {config.app_name} v{config.app_version} 启动中...")
    from app.adapters.factory import assert_no_mock_connectors_in_production
    assert_no_mock_connectors_in_production()
    logger.info(f"📝 环境: {'开发' if config.debug else '生产'}")
    logger.info(f"🌐 监听地址: http://{config.host}:{config.port}")
    logger.info(f"📚 API 文档: http://{config.host}:{config.port}/docs")
    
    # 容错预热 Milvus（非核心组件故障不得阻断主服务启动）
    logger.info("🔌 正在尝试预热 Milvus 连接...")
    try:
        milvus_manager.connect()
        logger.info("✅ Milvus 连接成功")
    except Exception as e:
        logger.warning(f"⚠️ Milvus 暂不可用，服务将以非向量降级模式启动: {e}")
    
    logger.info("=" * 60)
    
    yield
    
    # 关闭时执行
    logger.info("🔌 正在关闭 Milvus 连接...")
    milvus_manager.close()
    logger.info(f"👋 {config.app_name} 关闭")


# 创建 FastAPI 应用
app = FastAPI(
    title=config.app_name,
    version=config.app_version,
    description="基于 LangChain 的智能oncall运维系统",
    lifespan=lifespan
)

# 配置 CORS（禁止 * 与 allow_credentials=True 同时启用）
_cors_origins = list(config.cors_allowed_origins)
_cors_allow_credentials = config.cors_allow_credentials and ("*" not in _cors_origins)
if "*" in _cors_origins and config.cors_allow_credentials:
    logger.warning("检测到 CORS 包含通配符 '*'，已自动禁用 allow_credentials 以满足安全基线")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=_cors_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册全局统一错误契约处理器与 X-Request-ID 中间件
register_exception_handlers(app)

# 注册路由
app.include_router(health.router, tags=["健康检查"])
app.include_router(metrics_router, tags=["可观测指标"])
app.include_router(chat.router, prefix="/api", tags=["对话"])
app.include_router(file.router, prefix="/api", tags=["文件管理"])
app.include_router(aiops.router, prefix="/api", tags=["AIOps智能运维"])
app.include_router(v2_integrations.router, prefix="/api/v2", tags=["v2 告警接入"])
app.include_router(v2_incidents.router, prefix="/api/v2", tags=["v2 事件管理"])
app.include_router(v2_service_mappings.router, prefix="/api/v2", tags=["v2 服务目录"])
app.include_router(v2_diagnosis_runs.router, prefix="/api/v2", tags=["v2 诊断任务"])
app.include_router(v2_evidence.router, prefix="/api/v2", tags=["v2 证据溯源"])
app.include_router(v2_knowledge.router, prefix="/api/v2", tags=["v2 知识库管理"])
app.include_router(v2_contact_groups.router, prefix="/api/v2", tags=["v2 联系人组"])
app.include_router(v2_notifications.router, prefix="/api/v2", tags=["v2 通知与死信重放"])

# 挂载静态文件
static_dir = "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.get("/")
async def root():
    """返回首页"""
    index_path = os.path.join(static_dir, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {
        "message": f"Welcome to {config.app_name} API",
        "version": config.app_version,
        "docs": "/docs"
    }


if __name__ == "__main__":
    import uvicorn
    
    uvicorn.run(
        "app.main:app",
        host=config.host,
        port=config.port,
        reload=config.debug,
        log_level="info"
    )
