# Proposal

## Why

**诊断工作流**可以**通过受控只读适配器查询租户独立的真实 Prometheus 指标与腾讯云 CLS 日志并禁止生产加载 Mock**，从而**获取真实可信的故障现场数据**。

当前 `mcp_servers/cls_server.py` 与 `mcp_servers/monitor_server.py` 全为硬编码 Mock（对应 PRD-v2.0 §13、§17.1 与里程碑 M2）。生产诊断必须接入租户独立的真实 Prometheus Query API 与腾讯云 CLS 只读接口，具备凭证隔离、结果行数上限、敏感字段脱敏以及生产环境启动期拒绝 Mock Connector 的强护栏。

## What Changes

- 定义只读遥测适配器协议（`MetricsAdapter`、`LogsAdapter`），实现租户独立的真实 `PrometheusQueryAdapter`（`query` / `query_range` + 强制标签注入与超时）与 `TencentCLSAdapter`（真实腾讯云 CLS SearchLog API，支持时间范围、级别/服务/Pod 过滤、行数上限与正则脱敏）；
- 引入租户数据源凭证管理（从 Secret Manager / 加密字段按 `tenant_id` 加载只读凭证，绝不写死在代码或日志中）；
- 在生产模式（`APP_ENV=production`）启动自检中强制拒绝加载任何 Mock Connector；
- 实现 `GET /api/v2/integrations/health` 返回各租户 Prometheus/CLS/Milvus/LLM 的真实健康状态。

## Capabilities

### New Capabilities
- `readonly-telemetry-adapters`: 租户隔离的真实 Prometheus Query API 与腾讯云 CLS 只读查询适配器、结果脱敏及生产环境禁 Mock 启动守卫。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 新增模块：`app/adapters/prometheus.py`、`app/adapters/tencent_cls.py`、`app/adapters/factory.py`、`app/core/secrets.py`
- 新增依赖：`tencentcloud-sdk-python-cls`
- 里程碑：M2（真实诊断）
