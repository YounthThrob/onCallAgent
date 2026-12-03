"""
Planner 节点：制定执行计划
基于 LangGraph Plan-Execute-Replan 模式实现
"""

from textwrap import dedent
from typing import Dict, Any, List
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field
from loguru import logger

from app.core.llm_factory import llm_factory
from app.tools import DEFAULT_LOCAL_AGENT_TOOLS, retrieve_knowledge
from app.agent.mcp_client import get_cached_mcp_tools_safe
from .state import PlanExecuteState
from .utils import format_tools_description


class Plan(BaseModel):
    """计划的输出格式"""
    steps: List[str] = Field(
        description="完成任务所需的不同步骤。这些步骤应该按顺序执行，每一步都建立在前一步的基础上。"
    )


# Planner 提示词
planner_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            dedent("""
                作为一个专家级别的规划者，你需要将复杂的任务分解为可执行的步骤。

                可用工具列表（用于制定计划时参考）：

                {tools_description}

                注意：你的职责是制定计划，实际的工具调用由 Executor 负责执行。

                {experience_context}

                对于给定的任务，请创建一个简单的、逐步的计划来完成它。计划应该：
                - 将任务分解为逻辑上独立的步骤
                - 每个步骤应该明确使用哪些工具(如果需要工具的话)来获取信息, 最好能同时提供工具执行所需要的参数
                - 步骤之间应该有清晰的依赖关系
                - 步骤描述要具体、可操作
                - **如果有相关经验文档，请参考其中的方法和步骤制定计划**

                示例输入："分析当前系统的性能问题"
                示例输出（假设有对应工具）：
                步骤1: 使用 get_metrics 工具收集系统的 CPU 和内存使用情况
                步骤2: 使用 query_logs 工具检查最近的错误日志
                步骤3: 使用 query_database 工具分析慢查询日志
                步骤4: 综合以上信息生成性能分析报告
            """).strip(),
        ),
        ("placeholder", "{messages}"),
    ]
)


def should_prefetch_knowledge(input_text: str) -> bool:
    """判断规划阶段是否应提前检索知识库。

    当输入仅为通用告警巡检模板（尚未识别具体告警名称、服务名或异常特征）时，
    跳过盲检索以避免引入无关 SOP 噪音；改为在识别具体告警后由执行阶段按需检索。
    """
    text = (input_text or "").strip()
    if not text:
        return False
    generic_markers = ("诊断当前系统是否存在告警", "告警分析报告", "活跃告警清单")
    if any(marker in text for marker in generic_markers):
        return False
    return True


async def planner(state: PlanExecuteState) -> Dict[str, Any]:
    """
    规划节点：根据用户输入生成执行计划

    流程：
    1. 若任务包含明确故障实体，先查询内部文档获取相关经验；通用巡检任务跳过盲检索
    2. 通过统一安全降级加载可用工具列表
    3. 使用统一 LLM 工厂（planner 角色）生成结构化计划
    """
    logger.info("=== Planner：制定执行计划 ===")

    input_text = state.get("input", "")
    logger.info(f"用户输入长度: {len(input_text)}")

    try:
        # 步骤1: 按需查询内部文档获取相关经验
        experience_docs = ""
        if should_prefetch_knowledge(input_text):
            logger.info("检测到具体故障描述，查询内部文档寻找相关经验...")
            try:
                context_str = await retrieve_knowledge.ainvoke({"query": input_text})
                if context_str and context_str.strip():
                    experience_docs = context_str
                    logger.info(f"找到相关经验文档，长度: {len(experience_docs)}")
                else:
                    logger.info("未找到相关经验文档")
            except Exception as e:
                logger.warning(f"查询内部文档失败（已降级继续规划）: {e}")
        else:
            logger.info("通用告警巡检任务，跳过规划前盲检索 RAG（待识别具体告警后按需检索）")

        # 步骤2: 获取可用工具列表（MCP 统一安全降级与缓存）
        local_tools = list(DEFAULT_LOCAL_AGENT_TOOLS)
        mcp_tools, mcp_err = await get_cached_mcp_tools_safe()
        if mcp_err:
            logger.warning(f"Planner MCP 工具降级，仅使用本地工具: {mcp_err}")

        all_tools = local_tools + mcp_tools
        logger.info(f"可用工具数量: 本地 {len(local_tools)} + MCP {len(mcp_tools)}")

        tools_description = format_tools_description(all_tools)

        # 步骤3: 格式化经验文档上下文
        if experience_docs:
            experience_context = dedent(f"""
                ## 相关经验文档

                以下是从知识库中检索到的相关经验和最佳实践，请参考这些经验制定执行计划：

                {experience_docs}

                ---
            """).strip()
        else:
            experience_context = ""

        # 步骤4: 通过统一 LLM 工厂创建 planner 角色模型并生成计划
        llm = llm_factory.get_model(role="planner")
        planner_chain = planner_prompt | llm.with_structured_output(Plan)

        plan_result = await planner_chain.ainvoke({
            "messages": [("user", input_text)],
            "tools_description": tools_description,
            "experience_context": experience_context,
        })

        if isinstance(plan_result, Plan):
            plan_steps = plan_result.steps
        else:
            plan_steps = plan_result.get("steps", [])  # type: ignore

        logger.info(f"计划已生成，共 {len(plan_steps)} 个步骤")
        for i, step in enumerate(plan_steps, 1):
            logger.info(f"  步骤{i}: {step}")

        return {"plan": plan_steps}

    except Exception as e:
        logger.error(f"生成计划失败: {e}", exc_info=True)
        return {
            "plan": [
                "查询当前活跃告警列表并识别异常服务与时间范围",
                "结合已识别服务分析关键指标、日志或运维知识库",
                "汇总已确认证据与未验证项生成诊断报告",
            ]
        }
