"""健康检查接口

区分存活探针 (/health/live) 与真实依赖就绪探针 (/health/ready)，
同时保留 /health 与 /api/health 兼容路由。
"""

from typing import Any
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from app.config import config
from app.core.milvus_client import milvus_manager
from loguru import logger

router = APIRouter()


@router.get("/health/live")
async def liveness_check():
    """存活探针：仅检查应用进程存活，不依赖任何外部组件。"""
    return JSONResponse(
        status_code=200,
        content={
            "code": 200,
            "message": "服务存活",
            "data": {
                "service": config.app_name,
                "version": config.app_version,
                "status": "alive",
            },
        },
    )


async def _build_readiness_response() -> JSONResponse:
    """构建真实依赖就绪探针响应。"""
    health_data: dict[str, Any] = {  # pyright: ignore[reportExplicitAny]
        "service": config.app_name,
        "version": config.app_version,
        "status": "healthy",
    }

    try:
        milvus_healthy = milvus_manager.health_check()
        health_data["milvus"] = {
            "status": "connected" if milvus_healthy else "unhealthy",
            "message": "Milvus 连接正常" if milvus_healthy else "Milvus 连接异常或未就绪",
        }
    except Exception as e:
        logger.warning(f"Milvus 健康检查失败: {e}")
        health_data["milvus"] = {
            "status": "unhealthy",
            "message": f"Milvus 检查失败: {str(e)}",
        }

    overall_status = "healthy"
    status_code = 200

    if health_data["milvus"]["status"] != "connected":
        overall_status = "unhealthy"
        status_code = 503
        health_data["error"] = "向量数据库不可用"

    health_data["status"] = overall_status

    return JSONResponse(
        status_code=status_code,
        content={
            "code": status_code,
            "message": "服务就绪" if overall_status == "healthy" else "服务未就绪",
            "data": health_data,
        },
    )


@router.get("/health/ready")
async def readiness_check():
    """就绪探针：执行真实网络 RPC 探测关键依赖连通性。"""
    return await _build_readiness_response()


@router.get("/health")
@router.get("/api/health")
async def health_check():
    """兼容旧版健康检查路由（等价于 /health/ready）。"""
    return await _build_readiness_response()
