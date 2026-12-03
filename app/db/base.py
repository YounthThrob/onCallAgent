"""SQLAlchemy DeclarativeBase 定义"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """所有业务 ORM 模型的公共基类。"""
