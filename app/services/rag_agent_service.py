"""RAG Agent 服务 - 基于 LangGraph 的智能代理

使用统一 LLMFactory 与 LangChain create_agent 集成，
支持多轮安全消息裁剪、工具调用流式透传与 MCP 安全降级。
"""

from datetime import datetime
from textwrap import dedent
from typing import Annotated, Any, AsyncGenerator, Dict, Sequence

from langchain.agents import create_agent
from langchain.agents.middleware import before_model
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph.message import REMOVE_ALL_MESSAGES, add_messages
from loguru import logger
from typing_extensions import TypedDict

from app.config import config
from app.core.llm_factory import llm_factory
from app.tools import DEFAULT_LOCAL_AGENT_TOOLS
from app.agent.mcp_client import (
    get_cached_mcp_tools_safe,
    format_exception_chain,
    suggest_mcp_transport,
)


class AgentState(TypedDict):
    """Agent 状态"""
    messages: Annotated[Sequence[BaseMessage], add_messages]


def safe_trim_messages(
    messages: Sequence[BaseMessage],
    max_recent: int = 6,
) -> list[BaseMessage] | None:
    """安全裁剪消息历史，保证不拆散 AIMessage(tool_calls) 与 ToolMessage 配对。

    策略：
    - 若存在前导 SystemMessage，保留最多 1 条并去重其余重复 SystemMessage
    - 保留最近 max_recent 条非系统消息；若截断点落在 ToolMessage 上，向后对齐跳过孤立 ToolMessage
    - 若无需裁剪且无重复 SystemMessage，返回 None
    """
    if not messages:
        return None

    system_msgs = [m for m in messages if isinstance(m, SystemMessage)]
    non_system = [m for m in messages if not isinstance(m, SystemMessage)]

    has_duplicate_system = len(system_msgs) > 1
    if len(non_system) <= max_recent and not has_duplicate_system:
        return None

    start_idx = max(0, len(non_system) - max_recent)
    # 避免截断点以孤立 ToolMessage 开头（否则模型 API 会报非法消息序列错误）
    while start_idx < len(non_system) and isinstance(non_system[start_idx], ToolMessage):
        start_idx += 1

    # 如果前一条正好是带 tool_calls 的 AIMessage 且其 ToolMessage 被裁掉，也继续对齐到非孤立起点
    trimmed_non_system = list(non_system[start_idx:])
    prefix = [system_msgs[0]] if system_msgs else []
    return prefix + trimmed_non_system


@before_model
def trim_messages_middleware(state: AgentState, runtime: Any = None) -> dict[str, Any] | None:
    """LangChain Agent before_model 中间件：在模型调用前安全裁剪超长历史。"""
    messages = state.get("messages", [])
    new_messages = safe_trim_messages(messages, max_recent=6)
    if new_messages is None:
        return None

    logger.debug(f"修剪消息历史: {len(messages)} -> {len(new_messages)} 条")
    return {
        "messages": [
            RemoveMessage(id=REMOVE_ALL_MESSAGES),
            *new_messages,
        ]
    }


class RagAgentService:
    """RAG Agent 服务 - 使用 LangGraph + 统一 LLMFactory"""

    def __init__(self, streaming: bool = True):
        self.model_name = llm_factory.resolve_model_name(role="chat")
        self.streaming = streaming
        self.system_prompt = self._build_system_prompt()
        self.model = None
        self.tools = list(DEFAULT_LOCAL_AGENT_TOOLS)
        self.mcp_tools: list = []
        self.checkpointer = MemorySaver()
        self.agent = None
        self._agent_initialized = False

        logger.info(
            f"RAG Agent 服务初始化完成 (懒加载模型), model={self.model_name}, streaming={streaming}"
        )

    async def _initialize_agent(self):
        """异步初始化 Agent（含统一 LLMFactory、MCP 安全降级、系统提示词与裁剪中间件）"""
        if self._agent_initialized:
            return

        if self.model is None:
            self.model = llm_factory.get_model(role="chat", streaming=self.streaming)

        for name, server in config.mcp_servers.items():
            hint = suggest_mcp_transport(
                str(server.get("url", "")),
                str(server.get("transport", "")),
            )
            if hint:
                logger.warning(f"MCP 配置 [{name}]: {hint}")

        mcp_tools, mcp_err = await get_cached_mcp_tools_safe()
        if mcp_err:
            logger.warning(f"MCP 工具加载失败，将仅使用本地工具继续运行:\n{mcp_err}")
            self.mcp_tools = []
        else:
            self.mcp_tools = mcp_tools
            logger.info(f"成功加载 {len(mcp_tools)} 个 MCP 工具")

        all_tools = self.tools + self.mcp_tools

        self.agent = create_agent(
            self.model,
            tools=all_tools,
            system_prompt=self.system_prompt,
            middleware=[trim_messages_middleware],
            checkpointer=self.checkpointer,
        )

        self._agent_initialized = True

        if all_tools:
            tool_names = [tool.name if hasattr(tool, "name") else str(tool) for tool in all_tools]
            logger.info(f"可用工具列表: {', '.join(tool_names)}")

    def _build_system_prompt(self) -> str:
        """构建系统提示词"""
        return dedent("""
            你是一个专业的AI助手，能够使用多种工具来帮助用户解决问题。

            工作原则:
            1. 理解用户需求，选择合适的工具来完成任务
            2. 当需要获取实时信息或专业知识时，主动使用相关工具
            3. 基于工具返回的结果提供准确、专业的回答
            4. 如果工具无法提供足够信息，请诚实地告知用户

            回答要求:
            - 保持友好、专业的语气
            - 回答简洁明了，重点突出
            - 基于事实，不编造信息
            - 如有不确定的地方，明确说明

            请根据用户的问题，灵活使用可用工具，提供高质量的帮助。
        """).strip()

    async def query(
        self,
        question: str,
        session_id: str,
    ) -> str:
        """非流式处理用户问题（仅传 HumanMessage，避免每轮重复注入 SystemMessage）"""
        try:
            await self._initialize_agent()

            logger.info(f"[会话 {session_id}] RAG Agent 收到查询（非流式）: {question}")

            agent_input = {"messages": [HumanMessage(content=question)]}
            config_dict = {"configurable": {"thread_id": session_id}}

            result = await self.agent.ainvoke(
                input=agent_input,
                config=config_dict,
            )

            messages_result = result.get("messages", [])
            if messages_result:
                last_message = messages_result[-1]
                answer = (
                    last_message.content
                    if hasattr(last_message, "content")
                    else str(last_message)
                )
                logger.info(f"[会话 {session_id}] RAG Agent 查询完成（非流式）")
                return answer

            logger.warning(f"[会话 {session_id}] Agent 返回结果为空")
            return ""

        except Exception as e:
            logger.error(
                f"[会话 {session_id}] RAG Agent 查询失败（非流式）: "
                f"{format_exception_chain(e)}"
            )
            raise

    async def query_stream(
        self,
        question: str,
        session_id: str,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """流式处理用户问题，透传 content 与 tool_call 状态事件。"""
        try:
            await self._initialize_agent()

            logger.info(f"[会话 {session_id}] RAG Agent 收到查询（流式）: {question}")

            agent_input = {"messages": [HumanMessage(content=question)]}
            config_dict = {"configurable": {"thread_id": session_id}}
            emitted_tool_starts: set[str] = set()

            async for token, metadata in self.agent.astream(
                input=agent_input,
                config=config_dict,
                stream_mode="messages",
            ):
                node_name = (
                    metadata.get("langgraph_node", "unknown")
                    if isinstance(metadata, dict)
                    else "unknown"
                )
                message_type = type(token).__name__

                # 透传工具调用结束事件（ToolMessage）
                if isinstance(token, ToolMessage) or message_type == "ToolMessage":
                    tool_name = getattr(token, "name", None) or "unknown"
                    yield {
                        "type": "tool_call",
                        "data": {
                            "tool": tool_name,
                            "status": "end",
                            "tool_call_id": getattr(token, "tool_call_id", None),
                        },
                        "node": node_name,
                    }
                    continue

                if message_type in ("AIMessage", "AIMessageChunk"):
                    # 透传工具调用开始事件
                    tool_calls = getattr(token, "tool_calls", None) or []
                    for tc in tool_calls:
                        tc_name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", None)
                        tc_id = (tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)) or tc_name
                        if tc_name and tc_id not in emitted_tool_starts:
                            emitted_tool_starts.add(str(tc_id))
                            yield {
                                "type": "tool_call",
                                "data": {
                                    "tool": tc_name,
                                    "status": "start",
                                    "input": tc.get("args", {}) if isinstance(tc, dict) else {},
                                },
                                "node": node_name,
                            }

                    # 透传文本内容块
                    content_blocks = getattr(token, "content_blocks", None)
                    emitted_text = False
                    if content_blocks and isinstance(content_blocks, list):
                        for block in content_blocks:
                            if isinstance(block, dict) and block.get("type") == "text":
                                text_content = block.get("text", "")
                                if text_content:
                                    emitted_text = True
                                    yield {
                                        "type": "content",
                                        "data": text_content,
                                        "node": node_name,
                                    }
                    if not emitted_text:
                        raw_content = getattr(token, "content", "")
                        if isinstance(raw_content, str) and raw_content:
                            yield {
                                "type": "content",
                                "data": raw_content,
                                "node": node_name,
                            }

            logger.info(f"[会话 {session_id}] RAG Agent 查询完成（流式）")
            yield {"type": "complete"}

        except Exception as e:
            detail = format_exception_chain(e)
            logger.error(f"[会话 {session_id}] RAG Agent 查询失败（流式）: {detail}")
            yield {"type": "error", "data": detail}

    def get_session_history(self, session_id: str) -> list:
        """获取会话历史，准确区分 user / assistant / tool 角色。"""
        try:
            config_dict = {"configurable": {"thread_id": session_id}}
            checkpoint_tuple = self.checkpointer.get(config_dict)

            if not checkpoint_tuple:
                logger.info(f"获取会话历史: {session_id}, 消息数量: 0")
                return []

            if hasattr(checkpoint_tuple, "checkpoint"):
                checkpoint_data = checkpoint_tuple.checkpoint  # type: ignore
            else:
                checkpoint_data = checkpoint_tuple[0] if checkpoint_tuple else {}

            messages = checkpoint_data.get("channel_values", {}).get("messages", [])
            history = []

            for msg in messages:
                if isinstance(msg, SystemMessage):
                    continue
                if isinstance(msg, HumanMessage):
                    role = "user"
                elif isinstance(msg, ToolMessage):
                    role = "tool"
                elif isinstance(msg, AIMessage):
                    role = "assistant"
                else:
                    role = "assistant"

                content = msg.content if hasattr(msg, "content") else str(msg)
                if not isinstance(content, str):
                    content = str(content)

                timestamp = getattr(msg, "timestamp", None) or datetime.now().isoformat()
                history.append(
                    {
                        "role": role,
                        "content": content,
                        "timestamp": timestamp,
                    }
                )

            logger.info(f"获取会话历史: {session_id}, 消息数量: {len(history)}")
            return history

        except Exception as e:
            logger.error(f"获取会话历史失败: {session_id}, 错误: {e}")
            return []

    def clear_session(self, session_id: str) -> bool:
        """清空会话历史"""
        try:
            self.checkpointer.delete_thread(session_id)
            logger.info(f"已清除会话历史: {session_id}")
            return True
        except Exception as e:
            logger.error(f"清空会话历史失败: {session_id}, 错误: {e}")
            return False

    async def cleanup(self):
        """清理资源"""
        logger.info("RAG Agent 服务资源已清理")


# 全局单例 - 启用流式输出（模型与 MCP 均为懒加载）
rag_agent_service = RagAgentService(streaming=True)
