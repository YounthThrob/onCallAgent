"""日志配置模块

使用 Loguru 配置应用日志，并在输出前对常见敏感凭证进行脱敏。
"""

import re
import sys
from loguru import logger
from app.config import config

# 常见敏感信息脱敏规则（API Key、Bearer Token、手机号）
_SENSITIVE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE), r"\1***"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}\b"), "sk-***"),
    (
        re.compile(r"(api[_-]?key\s*[=:]\s*['\"]?)([^'\"\s,;]+)", re.IGNORECASE),
        r"\1***",
    ),
    (re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)"), r"\1****\2"),
]


def mask_sensitive_text(text: str) -> str:
    """对日志文本中的敏感凭证和手机号执行脱敏。"""
    masked = text
    for pattern, replacement in _SENSITIVE_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


def _mask_log_record(record: dict) -> None:
    """Loguru patcher：在所有 sink 输出前脱敏日志消息。"""
    if isinstance(record.get("message"), str):
        record["message"] = mask_sensitive_text(record["message"])


def setup_logger():
    """配置日志系统

    按照 Loguru 最佳实践配置全局 logger：
    1. 移除默认处理器
    2. 添加敏感字段脱敏 patcher
    3. 添加控制台输出（带颜色）
    4. 添加文件输出（按天轮转，自动压缩，异步写入；非 debug 模式强制关闭 diagnose）
    """
    logger.remove()
    logger.configure(patcher=_mask_log_record)

    # 添加控制台输出（带颜色格式）
    logger.add(
        sys.stdout,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{module}</cyan>.<cyan>{function}</cyan>:<cyan>{line}</cyan> | <level>{message}</level>",
        level="DEBUG" if config.debug else "INFO",
        colorize=True,
        backtrace=True,
        diagnose=config.debug,
    )

    # 添加文件输出（按天轮转，自动压缩；生产模式严禁开启 diagnose 防止栈帧变量泄露）
    logger.add(
        "logs/app_{time:YYYY-MM-DD}.log",
        rotation="00:00",
        retention="7 days",
        compression="zip",
        encoding="utf-8",
        enqueue=True,
        backtrace=True,
        diagnose=config.debug,
        level="INFO",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {module}.{function}:{line} | {message}",
    )


setup_logger()
