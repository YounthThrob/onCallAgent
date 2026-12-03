"""M0 Change 3: fix-rag-chat-session-and-streaming 单元测试"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage, ToolMessage

from app.services.rag_agent_service import RagAgentService, safe_trim_messages


def test_safe_trim_messages_dedupes_system_and_avoids_orphan_tool():
    """裁剪应去重多余 SystemMessage，且不以孤立 ToolMessage 开头。"""
    msgs = [
        SystemMessage(content="sys1"),
        HumanMessage(content="q1"),
        AIMessage(content="a1"),
        SystemMessage(content="sys2"),
        HumanMessage(content="q2"),
        AIMessage(content="", tool_calls=[{"id": "tc1", "name": "t1", "args": {}}]),
        ToolMessage(content="tool_out_1", tool_call_id="tc1", name="t1"),
        AIMessage(content="a2"),
        HumanMessage(content="q3"),
        AIMessage(content="a3"),
        HumanMessage(content="q4"),
        AIMessage(content="a4"),
    ]
    trimmed = safe_trim_messages(msgs, max_recent=6)
    assert trimmed is not None
    # 最多保留 1 条 SystemMessage
    sys_msgs = [m for m in trimmed if isinstance(m, SystemMessage)]
    assert len(sys_msgs) == 1
    # 非系统消息首条绝不能是孤立 ToolMessage
    non_sys = [m for m in trimmed if not isinstance(m, SystemMessage)]
    assert not isinstance(non_sys[0], ToolMessage)


@pytest.mark.asyncio
async def test_rag_query_does_not_append_system_message_per_turn():
    """query() 调用 Agent 时仅传入 HumanMessage，不重复注入 SystemMessage。"""
    svc = RagAgentService(streaming=False)
    fake_agent = MagicMock()
    fake_agent.ainvoke = AsyncMock(return_value={"messages": [AIMessage(content="ok")]})
    svc.agent = fake_agent
    svc._agent_initialized = True

    answer = await svc.query("hello", session_id="s1")
    assert answer == "ok"

    call_kwargs = fake_agent.ainvoke.call_args.kwargs
    sent_messages = call_kwargs["input"]["messages"]
    assert len(sent_messages) == 1
    assert isinstance(sent_messages[0], HumanMessage)


def test_get_session_history_distinguishes_roles():
    """历史记录应准确区分 user / assistant / tool 并跳过 SystemMessage。"""
    svc = RagAgentService(streaming=False)
    fake_checkpoint = SimpleNamespace(
        checkpoint={
            "channel_values": {
                "messages": [
                    SystemMessage(content="sys"),
                    HumanMessage(content="查告警"),
                    ToolMessage(content='{"alerts": []}', tool_call_id="1", name="query_prometheus_alerts"),
                    AIMessage(content="当前无告警"),
                ]
            }
        }
    )
    svc.checkpointer = MagicMock()
    svc.checkpointer.get.return_value = fake_checkpoint

    history = svc.get_session_history("s1")
    assert [item["role"] for item in history] == ["user", "tool", "assistant"]


@pytest.mark.asyncio
async def test_query_stream_emits_tool_call_and_content_events():
    """流式输出应透传 tool_call(start/end)、content 和 complete 事件。"""
    svc = RagAgentService(streaming=True)

    async def fake_astream(**kwargs):
        yield (
            AIMessageChunk(
                content="",
                tool_calls=[{"id": "call_1", "name": "retrieve_knowledge", "args": {"query": "cpu"}}],
            ),
            {"langgraph_node": "model"},
        )
        yield (
            ToolMessage(content="doc content", tool_call_id="call_1", name="retrieve_knowledge"),
            {"langgraph_node": "tools"},
        )
        yield (
            AIMessageChunk(content="诊断建议如下"),
            {"langgraph_node": "model"},
        )

    fake_agent = MagicMock()
    fake_agent.astream = fake_astream
    svc.agent = fake_agent
    svc._agent_initialized = True

    events = [ev async for ev in svc.query_stream("CPU 高怎么办", session_id="s2")]
    event_types = [e["type"] for e in events]
    assert "tool_call" in event_types
    assert "content" in event_types
    assert event_types[-1] == "complete"

    tool_events = [e["data"] for e in events if e["type"] == "tool_call"]
    assert tool_events[0]["status"] == "start"
    assert tool_events[0]["tool"] == "retrieve_knowledge"
    assert tool_events[1]["status"] == "end"
