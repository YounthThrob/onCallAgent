"""统一 LLM 工厂类

支持按 Agent 角色（planner / executor / reporter / chat）路由模型、
统一配置请求超时与重试，消除各节点散落实例化模型的问题。
"""

from typing import Literal, Optional

from langchain_openai import ChatOpenAI
from langchain_qwq import ChatQwen
from loguru import logger

from app.config import config

LLMRole = Literal["planner", "executor", "reporter", "chat"]

_DEFAULT_ROLE_TEMPERATURE: dict[str, float] = {
    "planner": 0.0,
    "executor": 0.0,
    "reporter": 0.0,
    "chat": 0.7,
}


class LLMFactory:
    """统一 LLM 工厂类"""

    DASHSCOPE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"

    @staticmethod
    def resolve_model_name(role: LLMRole = "chat", override: Optional[str] = None) -> str:
        """按角色解析最终模型名称。"""
        if override:
            return override
        if role == "planner":
            return config.planner_model or config.dashscope_model
        if role == "executor":
            return config.executor_model or config.dashscope_model
        if role == "reporter":
            return config.reporter_model or config.dashscope_model
        return config.rag_model or config.dashscope_model

    @staticmethod
    def get_model(
        role: LLMRole = "chat",
        *,
        streaming: bool = False,
        temperature: Optional[float] = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> ChatQwen:
        """按角色创建统一配置的 ChatQwen 实例。"""
        resolved_model = LLMFactory.resolve_model_name(role=role, override=model)
        resolved_temp = (
            temperature
            if temperature is not None
            else _DEFAULT_ROLE_TEMPERATURE.get(role, 0.0)
        )
        resolved_timeout = timeout if timeout is not None else config.llm_request_timeout
        resolved_retries = (
            max_retries if max_retries is not None else config.llm_max_retries
        )

        logger.debug(
            f"LLMFactory 创建模型: role={role}, model={resolved_model}, "
            f"temperature={resolved_temp}, streaming={streaming}, timeout={resolved_timeout}s"
        )
        return ChatQwen(
            model=resolved_model,
            api_key=config.dashscope_api_key,
            temperature=resolved_temp,
            streaming=streaming,
            timeout=resolved_timeout,
            max_retries=resolved_retries,
        )

    @staticmethod
    def create_chat_model(
        model: str | None = None,
        temperature: float = 0.7,
        streaming: bool = True,
        base_url: str | None = None,
        api_key: str | None = None,
    ) -> ChatOpenAI:
        """兼容方法：创建 OpenAI 兼容模式 ChatOpenAI 客户端。"""
        resolved_model = model or config.dashscope_model
        resolved_base_url = base_url or LLMFactory.DASHSCOPE_BASE_URL
        resolved_api_key = api_key or config.dashscope_api_key

        return ChatOpenAI(
            model=resolved_model,
            temperature=temperature,
            streaming=streaming,
            base_url=resolved_base_url,
            api_key=resolved_api_key,
            timeout=config.llm_request_timeout,
            max_retries=config.llm_max_retries,
            extra_body={"stream": streaming},
        )


# 全局 LLM 工厂实例
llm_factory = LLMFactory()
