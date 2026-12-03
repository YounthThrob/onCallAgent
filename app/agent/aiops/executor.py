"""
Executor 节点：执行单个步骤
支持前序上下文继承、有界多轮工具调用循环与 MCP 安全降级。
"""

from typing import Dict, Any, List, Tuple
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.prebuilt import ToolNode
from loguru import logger

from app.config import config
from app.core.llm_factory import llm_factory
from app.tools import DEFAULT_LOCAL_AGENT_TOOLS
from app.agent.mcp_client import get_cached_mcp_tools_safe
from .state import PlanExecuteState


def format_past_steps_context(
    past_steps: List[Tuple[str, str]],
    max_chars_per_step: int = 1500,
) -> str:
    """将前序步骤格式化为可供当前步骤继承的上下文摘要。"""
    if not past_steps:
        return "（尚无已执行步骤）"

    parts: List[str] = []
    for idx, (step_name, step_result) in enumerate(past_steps, 1):
        text = str(step_result or "")
        if len(text) > max_chars_per_step:
            head = text[: int(max_chars_per_step * 0.7)]
            tail = text[-int(max_chars_per_step * 0.25) :]
            text = (
                f"{head}\n...[中间已省略 {len(text) - len(head) - len(tail)} 字符]...\n{tail}"
            )
        parts.append(f"### 已完成步骤 {idx}: {step_name}\n{text}")
    return "\n\n".join(parts)


async def executor(state: PlanExecuteState) -> Dict[str, Any]:
    """
    执行节点：执行计划中的下一个步骤

    核心能力：
    1. 继承原始任务目标与前序 past_steps 执行结论，消除步骤间上下文断裂
    2. 支持有界多轮工具调用循环（受 config.aiops_max_tool_rounds 限制），防止单轮截断返回空串
    3. 统一通过 LLMFactory 获取模型与安全降级加载 MCP 工具
    """
    logger.info("=== Executor：执行步骤 ===")

    plan = state.get("plan", [])
    if not plan:
        logger.info("计划为空，跳过执行")
        return {}

    task = plan[0]
    original_input = state.get("input", "")
    past_steps = state.get("past_steps", [])
    max_rounds = max(1, int(config.aiops_max_tool_rounds))

    logger.info(f"当前任务: {task} (已继承 {len(past_steps)} 条前序步骤)")

    try:
        local_tools = list(DEFAULT_LOCAL_AGENT_TOOLS)
        mcp_tools, mcp_err = await get_cached_mcp_tools_safe()
        if mcp_err:
            logger.warning(f"Executor MCP 工具降级，仅使用本地工具: {mcp_err}")

        all_tools = local_tools + mcp_tools
        logger.info(f"可用工具数量: 本地 {len(local_tools)} + MCP {len(mcp_tools)}")

        llm = llm_factory.get_model(role="executor")
        llm_with_tools = llm.bind_tools(all_tools)
        tool_node = ToolNode(all_tools)

        # 构造包含原始目标摘要与前序步骤结果的上下文
        objective_preview = (
            original_input[:400] + "..." if len(original_input) > 400 else original_input
        )
        history_context = format_past_steps_context(past_steps)

        messages: List[Any] = [
            SystemMessage(
                content="""你是一个严谨的运维诊断执行助手，负责执行具体的排查步骤。

工作要求：
1. 充分参考【前序已完成步骤】中已经查出的服务名、告警名、时间范围、Topic ID 等真实实体，不要重复盲查或编造参数。
2. 按需连续调用合适工具完成当前步骤（支持多轮工具链调用）。
3. 如果工具调用失败或缺失数据，如实说明失败原因，严禁编造数据。
4. 聚焦当前步骤，返回清晰、结构化且包含关键证据的结论。"""
            ),
            HumanMessage(
                content=(
                    f"【总体目标摘要】\n{objective_preview}\n\n"
                    f"【前序已完成步骤】\n{history_context}\n\n"
                    f"【当前待执行步骤】\n{task}"
                )
            ),
        ]

        result = ""
        reached_round_limit = False

        # 有界多轮工具调用循环
        for round_idx in range(max_rounds):
            llm_response = await llm_with_tools.ainvoke(messages)
            tool_calls = getattr(llm_response, "tool_calls", None) or []

            if not tool_calls:
                result = (
                    llm_response.content
                    if hasattr(llm_response, "content") and llm_response.content
                    else str(llm_response)
                )
                break

            logger.info(
                f"Executor 第 {round_idx + 1}/{max_rounds} 轮检测到 {len(tool_calls)} 个工具调用"
            )
            messages.append(llm_response)
            tool_output = await tool_node.ainvoke({"messages": messages})
            new_tool_messages = tool_output.get("messages", [])
            messages.extend(new_tool_messages)
        else:
            reached_round_limit = True

        # 若达到工具轮次上限仍未产生文本总结，调用不绑定工具的模型做最终归纳
        if reached_round_limit or not str(result).strip():
            logger.warning(
                f"Executor 已达到单步最大工具轮次 ({max_rounds})，基于已收集工具结果生成降级总结"
            )
            messages.append(
                HumanMessage(
                    content=(
                        f"已达到单步最大工具调用轮次上限（{max_rounds} 轮）。"
                        "请停止继续调用工具，直接基于上述已获取的真实工具结果总结本步骤结论，"
                        "并明确指出尚未完成验证的部分。"
                    )
                )
            )
            summary_response = await llm.ainvoke(messages)
            summary_text = (
                summary_response.content
                if hasattr(summary_response, "content")
                else str(summary_response)
            )
            result = f"{summary_text}\n\n[注：本步骤已达单步工具调用上限（{max_rounds} 轮），已自动收敛总结]"

        logger.info(f"步骤执行完成，结果长度: {len(result)}")
        return {
            "plan": plan[1:],
            "past_steps": [(task, result)],
        }

    except Exception as e:
        logger.error(f"执行步骤失败: {e}", exc_info=True)
        return {
            "plan": plan[1:],
            "past_steps": [(task, f"执行失败: {str(e)}")],
        }
