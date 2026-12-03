"""M0 Change 4: fix-aiops-executor-context-and-tool-loop 单元测试"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.agent.aiops.executor import executor
from app.agent.aiops.planner import should_prefetch_knowledge
from app.agent.aiops.replanner import format_steps_for_replan


def test_should_prefetch_knowledge_skips_generic_patrol():
    """通用告警巡检模板应跳过前置盲 RAG，具体故障描述允许前置检索。"""
    assert should_prefetch_knowledge("诊断当前系统是否存在告警，生成告警分析报告") is False
    assert should_prefetch_knowledge("order-service 发生 OOMKilled 频繁重启") is True


def test_format_steps_for_replan_preserves_errors_beyond_300_chars():
    """超过上限的输出应显式标注省略且不丢失关键异常行。"""
    long_body = (
        ("正常日志行内容0123456789\n" * 60)
        + "ERROR: ConnectionPoolExhausted on order-service\n"
        + ("尾部日志内容0123456789\n" * 30)
    )
    assert len(long_body) > 1000
    summary = format_steps_for_replan([("查询错误日志", long_body)], max_chars_per_step=800)
    assert "ConnectionPoolExhausted" in summary
    assert "省略" in summary


@pytest.mark.asyncio
async def test_executor_inherits_past_steps_and_runs_multi_round_tools():
    """Executor 应继承前序步骤上下文并支持单步多轮工具链调用。"""
    captured_prompts = []

    round_responses = [
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "t1", "args": {"svc": "order-service"}}]),
        AIMessage(content="", tool_calls=[{"id": "c2", "name": "t2", "args": {"topic": "topic-001"}}]),
        AIMessage(content="已确认 order-service 在 topic-001 中出现连接池耗尽"),
    ]

    async def fake_ainvoke(messages):
        captured_prompts.append(messages)
        return round_responses.pop(0)

    fake_llm_with_tools = MagicMock()
    fake_llm_with_tools.ainvoke = fake_ainvoke

    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = fake_llm_with_tools

    fake_tool_node = MagicMock()
    fake_tool_node.ainvoke = AsyncMock(
        side_effect=[
            {"messages": [ToolMessage(content="topic-001", tool_call_id="c1", name="t1")]},
            {"messages": [ToolMessage(content="ERROR pool exhausted", tool_call_id="c2", name="t2")]},
        ]
    )

    state = {
        "input": "排查告警根因",
        "plan": ["查询异常服务的错误日志", "生成报告"],
        "past_steps": [("查询活跃告警", "发现 order-service 触发 HighLatency 告警")],
        "response": "",
    }

    with (
        patch("app.agent.aiops.executor.get_cached_mcp_tools_safe", AsyncMock(return_value=([], None))),
        patch("app.agent.aiops.executor.llm_factory.get_model", return_value=fake_llm),
        patch("app.agent.aiops.executor.ToolNode", return_value=fake_tool_node),
    ):
        out = await executor(state)

    # 验证上下文继承了步骤 1 的 order-service
    first_human_msg = captured_prompts[0][1].content
    assert "order-service" in first_human_msg
    assert "HighLatency" in first_human_msg
    # 验证完成了两轮工具调用并得到最终文本结论
    assert fake_tool_node.ainvoke.await_count == 2
    assert out["plan"] == ["生成报告"]
    assert "连接池耗尽" in out["past_steps"][0][1]


@pytest.mark.asyncio
async def test_executor_gracefully_summarizes_at_round_limit():
    """触达单步最大工具轮次上限时应停止调工具并输出收敛总结。"""
    always_tool = AIMessage(content="", tool_calls=[{"id": "c_loop", "name": "t1", "args": {}}])

    fake_llm_with_tools = MagicMock()
    fake_llm_with_tools.ainvoke = AsyncMock(return_value=always_tool)

    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = fake_llm_with_tools
    fake_llm.ainvoke = AsyncMock(return_value=AIMessage(content="基于已查数据的降级结论"))

    fake_tool_node = MagicMock()
    fake_tool_node.ainvoke = AsyncMock(
        return_value={"messages": [ToolMessage(content="partial data", tool_call_id="c_loop", name="t1")]}
    )

    state = {"input": "诊断", "plan": ["持续查日志"], "past_steps": [], "response": ""}

    with (
        patch("app.agent.aiops.executor.config.aiops_max_tool_rounds", 2),
        patch("app.agent.aiops.executor.get_cached_mcp_tools_safe", AsyncMock(return_value=([], None))),
        patch("app.agent.aiops.executor.llm_factory.get_model", return_value=fake_llm),
        patch("app.agent.aiops.executor.ToolNode", return_value=fake_tool_node),
    ):
        out = await executor(state)

    assert fake_tool_node.ainvoke.await_count == 2
    assert "降级结论" in out["past_steps"][0][1]
    assert "上限" in out["past_steps"][0][1]
