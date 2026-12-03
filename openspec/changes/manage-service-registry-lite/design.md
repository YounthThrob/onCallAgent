# Design

## Context

当前 v1 `mcp_servers/cls_server.py` 依赖模糊字符串匹配 `search_topic_by_service_name` 猜测主题，在真实生产环境中不可接受。

## Goals / Non-Goals

**Goals:**
- 提供轻量、租户隔离、可审计的 `ServiceMapping` 增删改查与确定性解析服务。

**Non-Goals:**
- 不建设完整 CMDB、服务拓扑图或发布系统集成（PRD §4 明确非目标）。

## Decisions

1. **唯一键约束**：在 `service_mappings` 上建立 `(tenant_id, service_name, environment)` 唯一约束，避免同名服务产生歧义映射。
2. **Prometheus 选择器校验**：入库前校验 `prometheus_label_selectors` 为合法键值字典，防止 PromQL 注入。
3. **软禁用优先**：支持 `enabled=False` 停用映射，保留历史诊断报告关联追溯能力。

## Risks / Trade-offs

- 初期需要租户管理员手工录入核心服务映射，后续可提供从 Prometheus labels 自动发现待确认草稿的辅助工具。
