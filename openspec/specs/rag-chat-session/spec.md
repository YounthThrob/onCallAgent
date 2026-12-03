# rag-chat-session Specification

## Purpose
规范 OnCall 智能对话助手的多轮会话消息管理、窗口裁剪、历史记录序列化与 SSE 工具事件流式推送行为。

## Requirements

### Requirement: 系统提示词禁止多轮重复累积
The RAG chat agent MUST NOT append duplicate `SystemMessage` entries into persisted conversation state across multiple turns of the same `session_id`.

#### Scenario: 同一会话连续发送三轮问题
- **WHEN** 用户使用同一 `session_id` 连续调用 `/api/chat` 三次
- **THEN** 检查点历史消息中 `SystemMessage` 数量不超过 1 条，且每次模型调用均生效系统提示词

### Requirement: 启用安全的消息窗口裁剪
The RAG chat agent MUST apply message trimming when conversation length exceeds the configured window, and MUST NOT orphan a `ToolMessage` without its preceding tool-calling `AIMessage`.

#### Scenario: 超长多轮含工具调用对话触发裁剪
- **WHEN** 会话消息数超过窗口上限且边界处存在工具调用对
- **THEN** 裁剪后的消息序列保持合法的 `AIMessage(tool_calls) -> ToolMessage` 配对，模型调用不因消息格式非法而报错

### Requirement: 历史记录准确区分消息角色
`get_session_history` MUST classify `HumanMessage` as `user`, `AIMessage` as `assistant`, and MUST either label `ToolMessage` as `tool` or exclude internal tool payloads from plain assistant bubbles.

#### Scenario: 查询包含工具调用的会话历史
- **WHEN** 客户端请求 `GET /api/chat/session/{session_id}`
- **THEN** 工具返回结果不会被错误标记为 `assistant` 对话内容

### Requirement: 流式对话透传工具调用状态事件
`query_stream` MUST emit `tool_call` events when tools start and complete during an agent turn, in addition to `content` and `complete` events.

#### Scenario: 用户提问触发知识库检索工具
- **WHEN** 客户端调用 `POST /api/chat_stream` 且 Agent 调用 `retrieve_knowledge`
- **THEN** SSE 流在最终文本输出前推送包含工具名称的 `tool_call` 事件
