# Tasks

## 1. 全链路 Tracing 与系统 Metrics

- [ ] 1.1 添加 `opentelemetry-api`、`opentelemetry-sdk`、`prometheus-client` 依赖并实现 `app/core/telemetry.py`（`trace_id` 透传、LLM/Tool Span 与非阻塞导出）
- [ ] 1.2 实现 `app/core/metrics.py` 定义核心业务指标并在各进程暴露 `/metrics`

## 2. 离线评测集与多入口容器化

- [ ] 2.1 在 `evals/datasets/` 构建脱敏故障回放评测集（覆盖高 CPU、OOM、慢响应、缺服务映射、数据源超时等场景）
- [ ] 2.2 实现 `evals/run_eval.py` 自动化评测脚本（校验工具准确率、100% Evidence 有效性、零幻觉断言与门禁退出码）
- [ ] 2.3 编写单仓库多入口 `Dockerfile` 与 `docker-compose.v2.yml`（含 5 个独立角色服务与优雅退出）

## 3. 自动化验证

- [ ] 3.1 编写测试验证 `/metrics` 指标输出、Tracing 导出失败不阻断业务，并成功运行 `evals/run_eval.py` 确定性评测基线
