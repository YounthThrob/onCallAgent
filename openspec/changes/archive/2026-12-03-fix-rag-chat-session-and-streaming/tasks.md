# Tasks

## 1. 修复上下文管理与裁剪

- [x] 1.1 修改 `app/services/rag_agent_service.py`，将系统提示词移至 `create_agent` 初始化参数，移除 `query()`/`query_stream()` 中重复传入的 `SystemMessage`
- [x] 1.2 重构 `trim_messages_middleware` 保护工具调用对完整性，并正式挂载到 Agent 图中

## 2. 修复历史角色与流式工具事件

- [x] 2.1 修复 `get_session_history()` 的消息类型判断，正确区分 `HumanMessage`、`AIMessage` 与 `ToolMessage`
- [x] 2.2 更新 `query_stream()` 在工具调用开始/结束时产出 `tool_call` 事件

## 3. 自动化验证

- [x] 3.1 编写单元测试验证多轮不重复累积 `SystemMessage`、超长含工具对话裁剪不破坏消息配对、历史角色准确及流式包含 `tool_call` 事件
