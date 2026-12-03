"""
Replanner 节点：重新规划或生成最终响应
保留关键异常与结构化摘要，避免 300 字符硬截断导致盲决策。
"""

from textwrap import dedent
from typing import Dict, Any, List, Tuple
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field
from loguru import logger

from app.core.llm_factory import llm_factory
from app.tools import DEFAULT_LOCAL_AGENT_TOOLS
from app.agent.mcp_client import get_cached_mcp_tools_safe
from .state import PlanExecuteState
from .utils import format_tools_description


class Response(BaseModel):
    """最终响应的格式"""
    response: str = Field(description="对用户的最终响应")


class Act(BaseModel):
    """重新规划的输出格式"""
    action: str = Field(
        description="""下一步的行动，必须是以下三种之一：
        - 'continue': 当前计划合理，继续执行下一个步骤
        - 'replan': 当前计划需要调整，提供新的步骤列表
        - 'respond': 计划已完成且信息充足，生成最终响应"""
    )
    new_steps: List[str] = Field(
        default_factory=list,
        description="新的步骤列表（如果 action 是 'replan'，这些步骤会替换剩余计划）"
    )


replanner_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            dedent("""
                作为一个重新规划专家，你需要根据已执行的步骤决定下一步行动。

                可用工具列表（用于制定计划时参考）：

                {tools_description}

                注意：你的职责是制定或调整计划，实际的工具调用由 Executor 负责执行。

                你有三个选择（按优先级排序）：

                **1. 'respond' - 信息充足，立即生成最终响应** 【最高优先级】
                   - 使用场景：当前信息已经足够回答用户问题
                   - 决策标准：
                     * 已执行步骤 >= 3 且获取了关键信息
                     * 或者已执行步骤 >= 5（无论结果如何）
                     * 或者当前信息完全满足任务需求
                   - 不要等到"完美"才响应，"足够好"就应该立即 respond

                **2. 'continue' - 当前计划合理，继续执行** 【次优先级】
                   - 使用场景：剩余计划合理且必要
                   - 决策标准：剩余步骤确实能提供关键信息

                **3. 'replan' - 当前计划有严重问题** 【最低优先级，谨慎使用】
                   - 使用场景：原计划明显错误或遗漏关键步骤
                   - 严格限制：
                     * 新步骤数量必须 <= 当前剩余步骤数
                     * 优先简化计划，不要添加不必要的步骤
                     * 总步骤数已执行 >= 5 次时，禁止 replan，只能 respond

                **决策优先级口诀：**
                "优先结束 > 保持不变 > 调整计划"
                "信息足够就响应，不要追求完美"
            """).strip(),
        ),
        ("placeholder", "{messages}"),
    ]
)

response_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            dedent("""
                根据原始任务和已执行步骤的结果，生成一个全面的最终响应。

                响应要求：
                - 清晰、结构化，区分已确认事实、推断与未验证项
                - 基于实际数据，不要编造
                - 如果某些步骤失败或数据源不可用，要诚实说明
                - 使用 Markdown 格式
            """).strip(),
        ),
        ("placeholder", "{messages}"),
    ]
)


def format_steps_for_replan(
    past_steps: List[Tuple[str, str]],
    max_chars_per_step: int = 1500,
) -> str:
    """结构化格式化已执行步骤，避免 300 字符硬截断丢失关键异常与堆栈。"""
    if not past_steps:
        return "无"

    formatted: List[str] = []
    error_keywords = ("error", "exception", "fail", "oom", "timeout", "失败", "异常", "告警", "firing")

    for idx, (step, raw_result) in enumerate(past_steps, 1):
        text = str(raw_result or "")
        status = "失败/降级" if any(k in text.lower() for k in ("执行失败", "failed", "error")) else "完成"

        if len(text) <= max_chars_per_step:
            body = text
        else:
            # 提取包含错误/关键特征的行，确保不被压缩丢弃
            lines = text.splitlines()
            key_lines = [
                line for line in lines
                if any(kw in line.lower() for kw in error_keywords)
            ][:15]
            key_block = "\n".join(key_lines)

            budget = max(400, max_chars_per_step - len(key_block) - 120)
            head_len = int(budget * 0.7)
            tail_len = budget - head_len
            omitted = max(0, len(text) - head_len - tail_len)
            body = f"{text[:head_len]}\n...[中间省略 {omitted} 字符]...\n{text[-tail_len:]}"
            if key_block:
                body += f"\n[保留的关键异常/告警行]:\n{key_block}"

        formatted.append(f"### 步骤 {idx} [{status}]: {step}\n结果:\n{body}")

    return "\n\n".join(formatted)


async def replanner(state: PlanExecuteState) -> Dict[str, Any]:
    """
    重新规划节点：决定是继续、调整计划还是生成最终响应
    """
    logger.info("=== Replanner：重新规划 ===")

    input_text = state.get("input", "")
    plan = state.get("plan", [])
    past_steps = state.get("past_steps", [])

    logger.info(f"剩余计划步骤: {len(plan)} | 已执行步骤: {len(past_steps)}")

    MAX_STEPS = 8
    if len(past_steps) >= MAX_STEPS:
        logger.warning(f"已执行 {len(past_steps)} 个步骤，超过最大限制 {MAX_STEPS}，强制生成最终响应")
        return await _generate_response(state)

    # 没有剩余计划，直接生成最终响应
    if not plan:
        logger.info("计划已执行完毕，生成最终响应")
        return await _generate_response(state)

    # 获取可用工具列表（安全降级与缓存）
    local_tools = list(DEFAULT_LOCAL_AGENT_TOOLS)
    mcp_tools, mcp_err = await get_cached_mcp_tools_safe()
    if mcp_err:
        logger.warning(f"Replanner MCP 工具降级，仅使用本地工具: {mcp_err}")
    all_tools = local_tools + mcp_tools
    tools_description = format_tools_description(all_tools)

    llm = llm_factory.get_model(role="planner")
    steps_summary = format_steps_for_replan(past_steps)

    logger.info("还有剩余计划，评估下一步行动")
    replanner_chain = replanner_prompt | llm.with_structured_output(Act)

    try:
        messages = [
            ("user", f"原始任务: {input_text}"),
            ("user", f"已执行的步骤:\n{steps_summary}"),
            ("user", f"剩余计划: {', '.join(plan)}"),
            ("user", f"重要提示：已执行 {len(past_steps)} 个步骤，请优先考虑是否信息已足够生成响应（respond）"),
        ]

        act = await replanner_chain.ainvoke({
            "messages": messages,
            "tools_description": tools_description,
        })

        if isinstance(act, Act):
            action = act.action
            new_steps = act.new_steps
        else:
            action = act.get("action", "continue")  # type: ignore
            new_steps = act.get("new_steps", [])  # type: ignore

        logger.info(f"Replanner 决策: {action}")

        if action == "respond":
            logger.info("决定生成最终响应")
            return await _generate_response(state)

        elif action == "replan":
            if len(new_steps) > len(plan):
                logger.warning(
                    f"新步骤数 {len(new_steps)} > 剩余步骤数 {len(plan)}，强制截断为 {len(plan)} 个步骤"
                )
                new_steps = new_steps[: len(plan)]

            if len(past_steps) >= 5:
                logger.warning(f"已执行 {len(past_steps)} 个步骤，禁止重新规划，强制生成响应")
                return await _generate_response(state)

            logger.info(f"决定调整计划，新步骤数量: {len(new_steps)}")
            if new_steps:
                return {"plan": new_steps}
            logger.warning("replan 但未提供新步骤，继续执行原计划")
            return {}

        else:
            logger.info("决定继续执行当前计划")
            return {}

    except Exception as e:
        logger.error(f"重新规划失败: {e}, 继续执行剩余计划")
        return {}


async def _generate_response(state: PlanExecuteState) -> Dict[str, Any]:
    """生成最终响应（使用 reporter 角色模型）。"""
    logger.info("生成最终响应...")

    input_text = state.get("input", "")
    past_steps = state.get("past_steps", [])

    execution_history = "\n\n".join(
        [f"### 步骤: {step}\n**结果:**\n{result}" for step, result in past_steps]
    )

    llm = llm_factory.get_model(role="reporter")
    response_gen = response_prompt | llm.with_structured_output(Response)

    try:
        messages = [
            ("user", f"原始任务: {input_text}"),
            ("user", f"执行历史:\n{execution_history}"),
            ("user", "请基于以上信息生成全面的最终响应"),
        ]

        response_obj = await response_gen.ainvoke({"messages": messages})

        if isinstance(response_obj, Response):
            final_response = response_obj.response
        else:
            final_response = response_obj.get("response", "")  # type: ignore

        if not final_response or not final_response.strip():
            raise ValueError("模型返回空响应")

        logger.info(f"最终响应生成完成，长度: {len(final_response)}")
        return {"response": final_response}

    except Exception as e:
        logger.error(f"生成响应失败: {e}")
        fallback_response = (
            f"# 任务执行结果\n\n"
            f"## 原始任务\n{input_text}\n\n"
            f"## 执行的步骤\n{_format_simple_steps(past_steps)}\n\n"
            f"## 说明\n由于系统异常，无法生成完整响应。以上是已收集的信息。\n"
        )
        return {"response": fallback_response}


def _format_simple_steps(past_steps: list) -> str:
    """格式化步骤列表（后备兜底版）"""
    if not past_steps:
        return "无"

    formatted = []
    for i, (step, result) in enumerate(past_steps, 1):
        result_str = str(result or "")
        result_preview = result_str[:300] + "..." if len(result_str) > 300 else result_str
        formatted.append(f"{i}. **{step}**\n   {result_preview}\n")

    return "\n".join(formatted)
