"""异步数据库引擎与会话管理（懒加载，无导入期连接副作用）"""

from collections.abc import AsyncGenerator
from typing import Optional

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import config

_engine: Optional[AsyncEngine] = None
_session_factory: Optional[async_sessionmaker[AsyncSession]] = None


def get_engine(database_url: Optional[str] = None) -> AsyncEngine:
    """获取或懒加载全局异步数据库引擎。"""
    global _engine
    if database_url is not None:
        return create_async_engine(database_url, echo=config.database_echo, future=True)
    if _engine is None:
        _engine = create_async_engine(
            config.database_url,
            echo=config.database_echo,
            future=True,
            pool_pre_ping=True,
        )
    return _engine


def get_session_factory(
    engine: Optional[AsyncEngine] = None,
) -> async_sessionmaker[AsyncSession]:
    """获取或懒加载全局异步会话工厂。"""
    global _session_factory
    if engine is not None:
        return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            get_engine(),
            expire_on_commit=False,
            class_=AsyncSession,
        )
    return _session_factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖注入：提供异步数据库会话。"""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def close_engine() -> None:
    """关闭全局异步数据库引擎（用于优雅退出）。"""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
