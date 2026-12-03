# Tasks

## 1. 修复 Executor 上下文与多轮工具循环

- [x] 1.1 修改 `app/agent/aiops/executor.py`，向提示词注入原始任务摘要与 `past_steps` 前序结论
- [x] 1.2 将 `executor.py` 单轮工具调用重构为带 `MAX_TOOL_ROUNDS` 上限的多轮循环，并在超限时生成降级总结

## 2. 优化 Planner、Replanner 与图终止条件

- [x] 2.1 修改 `app/agent/aiops/replanner.py`，移除 `result[:300]` 硬截断，替换为带错误保留的结构化摘要格式化函数
- [x] 2.2 修改 `app/agent/aiops/planner.py`，避免对通用无实体 Prompt 盲目触发 RAG 检索
- [x] 2.3 修复 `app/services/aiops_service.py` 中 `should_continue` 空计划无响应直接 `END` 的边界缺陷

## 3. 自动化验证

- [x] 3.1 编写单元测试（Mock LLM 与工具）验证步骤间上下文继承、单步三轮工具链调用、达轮次上限优雅降级及空计划兜底响应
