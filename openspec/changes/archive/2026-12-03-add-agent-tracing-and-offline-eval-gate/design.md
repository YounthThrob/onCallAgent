# Design

## Context

PRD-v2.0 §21 要求监控告警链路、通知链路、诊断链路与模型成本，并在 §21.2 要求具备 Tracing 与离线评测门禁；§6 建议保持单代码仓库、独立部署 5 类入口进程。

## Goals / Non-Goals

**Goals:**
- 低侵入的 OTel Tracing + Prometheus `/metrics`；
- 可在 CI 中脱离真实云环境运行的离线故障回放评测（基于回放录制/Mock 遥测夹具）；
- 单镜像多启动命令（`CMD` 切换 `alert-gateway` / `outbox-relay` / `notification-worker` / `diagnosis-worker` / `web-api`）。

**Non-Goals:**
- 不自建 Tracing 存储后端（对接标准 OTLP / Langfuse）。

## Decisions

1. **非阻塞异步 Span 导出**：使用 OTel `BatchSpanProcessor`，当观测后端不可达时自动丢弃导出而非拖慢诊断主链路。
2. **双模式评测**：离线 CI 模式支持使用确定性录制夹具验证编排逻辑、EvidenceValidator 与降级路径；准生产模式支持真实 LLM 跑 Golden Dataset 量化准确率。
3. **多入口 `Dockerfile`**：一份 Python 镜像通过不同 entrypoint 命令启动 5 个角色进程，配合优雅退出（`SIGTERM` 等待当前任务结束或安全释放锁）。

## Risks / Trade-offs

- 真实 LLM 评测存在一定随机性与费用，CI 每次 PR 跑确定性夹具回归，定时/发版前跑真实 LLM 全量评测。
