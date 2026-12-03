# Design

## Context

`app/services/rag_agent_service.py` 中 `trim_messages_middleware` 是死代码，且 `query()`/`query_stream()` 每次都将 `[SystemMessage, HumanMessage]` 传给带 `MemorySaver` 的 `create_agent()`。

## Goals / Non-Goals

**Goals:**
- 修复多轮消息累积、裁剪失效、角色误标与流式事件缺失；
- 保持对外 `/api/chat` 与 `/api/chat_stream` 响应协议向后兼容。

**Non-Goals:**
- 不在本 change 内将 `MemorySaver` 替换为 PostgreSQL Checkpointer（将在 M1 引入 PostgreSQL 后统一切换）。

## Decisions

1. **SystemPrompt 下沉到 Agent 定义层**：在 `create_agent(..., system_prompt=self.system_prompt)` 注入系统提示词，单轮调用只传 `{"messages": [HumanMessage(content=question)]}`。
2. **工具对安全的裁剪函数**：实现 `safe_trim_messages`，从尾部按轮次截取，若截断点落在 `ToolMessage` 上则向前或向后对齐到完整的 `HumanMessage` 边界。
3. **流式事件解析**：在 `astream(..., stream_mode=["messages", "updates"])` 或解析 `AIMessageChunk.tool_call_chunks` / `ToolMessage` 时发出 `{"type": "tool_call", "data": ...}`。

## Risks / Trade-offs

- 不同版本 `langchain`/`langgraph` 对 `create_agent` 参数名（`prompt` vs `system_prompt`）有差异，需在单测中锁定当前 `uv.lock` 版本签名。
