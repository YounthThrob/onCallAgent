# Proposal

## Why

**值班工程师**可以**在运维问答助手中进行多轮对话并实时看到工具调用与准确的历史角色区分**，从而**避免上下文膨胀报错并获得透明可靠的排障对话体验**。

当前 `app/services/rag_agent_service.py` 存在四处核心缺陷（对应 PRD-v2.0 §14.4 与里程碑 M0）：
1. 每轮对话都向带 `checkpointer` 的状态中重复注入 `SystemMessage`；
2. 已实现的 `trim_messages_middleware` 从未挂载到 `create_agent()`，长会话必然溢出上下文窗口；
3. `get_session_history` 把 `ToolMessage` 误标为 `assistant`；
4. `query_stream()` 从未产出 `tool_call` 事件，前端无法展示工具执行进度。

## What Changes

- 将 `system_prompt` 通过 `create_agent(..., system_prompt=...)` 在模型调用层注入，调用时仅传入 `HumanMessage`；
- 将消息窗口裁剪逻辑挂载到 Agent 图中间件，且裁剪时确保不拆散 `AIMessage(tool_calls)` 与对应 `ToolMessage`；
- 修正 `get_session_history()` 对 `HumanMessage`、`AIMessage`、`ToolMessage` 的角色映射与过滤策略；
- 完善 `query_stream()`，实时产出 `tool_call`（start/end）与 `content` 事件，对齐 `app/api/chat.py` 已有 SSE 协议。

## Capabilities

### New Capabilities
- `rag-chat-session`: OnCall 对话助手的多轮上下文去重、安全窗口裁剪、准确历史角色映射与流式工具事件透传。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 影响文件：`app/services/rag_agent_service.py`、`app/api/chat.py`
- 里程碑：M0（v1 核心缺陷修复）
