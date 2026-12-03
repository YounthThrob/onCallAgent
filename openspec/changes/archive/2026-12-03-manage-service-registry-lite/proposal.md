# Proposal

## Why

**租户运维管理员**可以**维护服务与 Prometheus 标签选择器及腾讯云 CLS Topic 的映射关系**，从而**让诊断流程精准定位目标数据源而不依赖 Agent 猜测**。

在缺少 CMDB 的现状下（对应 PRD-v2.0 §9 与里程碑 M2），如果放任 Agent 模糊搜索或自行猜测 CLS Topic，会导致跨服务误查日志甚至跨租户越权风险。必须建设轻量服务目录 Service Registry Lite，作为诊断流程解析数据源的唯一权威映射。

## What Changes

- 在 PostgreSQL 新增 `service_mappings` 表（字段含 `tenant_id`、`service_name`、`environment`、`prometheus_label_selectors`、`cls_region`、`cls_logset_id`、`cls_topic_id`、`cls_query_template`、`contact_group_id`、`enabled`）；
- 实现租户隔离的 Service Registry Lite CRUD API（`/api/v2/service-mappings`）并记录所有变更审计日志；
- 实现 `ServiceRegistryResolver`：按 `(tenant_id, service_name, environment)` 精准解析映射，缺失映射时返回显式 `UNMAPPED` 标记，绝不模糊回退到其他 Topic 或跨租户记录。

## Capabilities

### New Capabilities
- `service-registry-lite`: 租户级轻量服务目录管理与确定性数据源映射解析。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/api/v2/service_mappings.py`、`app/services/service_registry.py`
- 影响文件：`app/db/models.py`
- 里程碑：M2（真实诊断）
