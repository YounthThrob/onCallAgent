# 智能运维系统 v2.0 产品需求文档

| 项目 | 内容 |
|---|---|
| 文档版本 | 2.0 |
| 产品版本 | v2.0 |
| 文档状态 | 需求基线（已合并 v1 架构与业务诊断结论） |
| 更新日期 | 2026-12-03 |
| 产品形态 | 多租户、自动触发、只读诊断、通知与报告 |

## 1. 产品定义

智能运维系统 v2.0 是面向真实生产环境的多租户自动诊断平台。系统接收各租户 Alertmanager 推送的告警，可靠发送飞书、短信或电话通知，并自动查询 Prometheus 指标与腾讯云 CLS 日志，通过确定性 Workflow 和受限 Agent 生成带证据的诊断报告及处置建议。

系统不执行重启、扩容、回滚等生产变更。AI、Milvus、CLS 或 Prometheus 故障不得阻断原始告警通知。

### 1.1 v1.x 现状问题与 v2.0 演进基线

v1.x 原型在真实生产落地中存在以下关键差距，v2.0 必须逐项收敛：

| 问题维度 | v1.x 现状缺陷 | v2.0 生产演进要求 |
|---|---|---|
| 触发与解耦 | 手动触发硬编码 Prompt；告警与诊断未分离 | Alertmanager Webhook 事件驱动；PostgreSQL Outbox + RabbitMQ 解耦通知与诊断 |
| Agent 编排 | Executor 无前序上下文且仅单轮工具调用；Replanner 300 字符硬截断；Planner 盲检索 RAG | Workflow-first Hybrid；结构化上下文传递；受限多轮 ReAct 工具循环；按需 RAG |
| 状态与架构 | `MemorySaver` 纯内存态；导入期强连 Milvus；同步 I/O 阻塞事件循环；LLM 实例化碎片化 | PostgreSQL 持久化状态；资源懒加载与依赖注入；全链路异步 I/O 与后台索引；统一 LLM 工厂 |
| RAG 与知识库 | 仅 L2 稠密检索无重排/阈值；启动期自动 `drop_collection`；索引失败吞错返回 200 | Hybrid Search（BM25+向量）+ Rerank + 阈值过滤；禁止自动删库；文档全生命周期异步索引 |
| 安全与稳定性 | `/api/index_directory` 任意路径遍历；日志 `diagnose=True` 泄密；无鉴权/限流；假健康检查 | 移除任意路径索引；生产日志脱敏；RBAC + 多租户隔离；并发/配额/超时熔断；真实探活 |
| 可观测与质量 | 仅文本日志；零单测、零 Agent 离线评测集 | OpenTelemetry/Langfuse 链路追踪 + Token 归因；自动化单测 + 故障回放评测门禁 |

## 2. 已确认决策

| 决策项 | v2.0 方案 |
|---|---|
| 日志平台 | 腾讯云 CLS |
| 指标与告警 | Prometheus + Alertmanager |
| CMDB | 暂无，建设轻量服务目录 Service Registry Lite |
| 发布平台 | 暂无，不在报告中虚构发布信息 |
| 告警等级 | 暂无正式标准，兼容现有 `severity` 标签但不作为唯一依据 |
| 诊断触发 | v2.0 首期仅支持告警自动触发 |
| 手动诊断 | P1 后续能力 |
| 多租户 | 必须支持 |
| 飞书 | 自定义机器人，仅单向通知 |
| 短信 | 腾讯云短信 SMS，通知类模板 |
| 电话 | 腾讯云语音消息 VMS，语音通知模板 |
| 联系人 | 租户级静态联系人组，后续再接值班排班系统 |
| 自动处置 | 不支持，只输出诊断报告与处置建议 |
| 人工评价 | 首期不支持 |
| 模型预算 | 业务预算待定，但必须设置技术上限和降级策略 |

## 3. 产品目标

1. 可靠接收真实 Alertmanager 告警并处理 firing、resolved 及重复投递。
2. 将原始告警通知链路与 AI 诊断链路隔离。
3. 对符合条件的 firing 告警自动发起智能诊断。
4. 查询租户独立的 Prometheus 与腾讯云 CLS 真实数据。
5. 生成区分事实、推断和未验证项的诊断报告。
6. 通过飞书、短信和电话完成分级通知及失败升级。
7. 实现租户数据、凭证、知识库、配额和通知渠道隔离。
8. 保证任务可恢复、可审计、可限流、可降级。

## 4. 非目标

- 不自动重启、扩容或回滚生产服务。
- 不允许 Agent 直接执行生产写操作。
- 不建设完整 CMDB、ITSM 或值班排班系统。
- 不支持个人微信通知。
- 不承诺所有故障都能确定唯一根因。
- 不因 v2.0 版本号而拆分成大量独立微服务。

## 5. 核心设计原则

### 5.1 Workflow-first Hybrid

- Workflow 管理告警持久化、Incident 生命周期、重试、超时、并发、通知和降级。
- Agent 仅负责提出假设、选择允许的补充查询、关联证据和生成报告。
- Tool Gateway 决定工具是否允许调用，Agent 不拥有最终权限。
- Evidence Validator 校验报告引用的证据是否真实存在。

### 5.2 告警优先于智能

关键告警链路不得依赖 LLM、Milvus、MCP、CLS 或 Prometheus。诊断失败只能影响增强报告，不能影响原始告警送达。

### 5.3 事实与推断分离

报告必须将内容分为：

- 已确认事实：真实工具直接返回的数据。
- 合理推断：Agent 基于证据形成的候选解释。
- 未验证项：由于缺少数据或数据源失败而无法确认的内容。
- 处置建议：需要人工判断和执行的建议。

## 6. 总体架构

```mermaid
flowchart TB
    AM["各租户 Alertmanager"] --> GW["Alert Gateway<br/>租户识别·鉴权·校验·去重"]
    GW --> PG[("PostgreSQL HA<br/>Tenant·Incident·Alert·Run·Evidence·Outbox")]
    PG --> RELAY["Outbox Relay"]
    RELAY --> MQ[("RabbitMQ")]

    MQ --> NW["Notification Worker"]
    NW --> FS["飞书自定义机器人"]
    NW --> SMS["腾讯云短信 SMS"]
    NW --> VMS["腾讯云语音消息 VMS"]
    NW -. "超过重试上限" .-> DLQ[("通知死信队列")]

    MQ --> POLICY["Auto Diagnosis Policy<br/>并发·冷却·配额"]
    POLICY --> DW["Diagnosis Worker"]
    DW --> WF["Diagnosis Workflow"]
    WF --> AGENT["受限 Diagnosis Agent"]
    AGENT --> TOOL["Tool Gateway"]
    TOOL --> PROM["租户 Prometheus Query API"]
    TOOL --> CLS["租户腾讯云 CLS"]
    TOOL --> REG["Service Registry Lite"]
    TOOL --> RAG["知识库检索"]
    RAG --> MILVUS[("Milvus")]
    WF --> VALIDATE["Evidence Validator"]
    VALIDATE --> REPORT["Report Generator"]
    REPORT --> PG

    ADMIN["管理后台 / OpenAPI"] --> API["Web API<br/>认证·RBAC·审计"]
    API --> PG
```

建议保持一个代码仓库，独立部署为：

- `alert-gateway`：接收、校验、去重和持久化，不导入 LLM、Milvus 或 MCP。
- `outbox-relay`：将 PostgreSQL Outbox 可靠投递到 RabbitMQ。
- `notification-worker`：负责飞书、短信、电话、重试和死信。
- `diagnosis-worker`：负责 Workflow、Agent 和真实数据查询。
- `web-api`：负责管理、查询、审计和健康检查。

## 7. 多租户设计

### 7.1 租户识别

Alertmanager 使用租户独立的接入地址：

```text
POST /api/v2/integrations/alertmanager/{integration_key}
```

`integration_key` 映射至租户及集成配置。系统不得信任请求体内自行声明的 `tenant_id`。

### 7.2 隔离范围

以下实体必须包含 `tenant_id`：

- Incident、Alert、DiagnosisRun、DiagnosisStep、Evidence。
- Notification、ContactGroup、ServiceMapping。
- IntegrationConfig、KnowledgeBase、AuditLog。

每个租户独立配置：

- Alertmanager Token 或签名密钥。
- Prometheus 地址及只读凭证。
- 腾讯云 CLS 子账号凭证、Region、Logset 和 Topic。
- 飞书机器人 Webhook 及签名密钥。
- 腾讯云 SMS/VMS 应用、模板和联系人组。
- 并发、Token和每日诊断配额。
- Milvus Collection 或强制租户过滤分区。

任何查询都必须在服务层强制加入 `tenant_id`，不得仅依靠前端传参实现隔离。

## 8. 告警标签规范

### 8.1 标准标签

推荐 Alertmanager 统一输出：

| 标签 | 要求 | 说明 |
|---|---|---|
| `alertname` | 必填 | 告警名称 |
| `service` | 推荐必填 | 规范服务标识 |
| `environment` | 推荐必填 | `production`、`staging` 等 |
| `cluster` | 可选 | 集群 |
| `namespace` | 可选 | Kubernetes namespace |
| `instance` | 可选 | 实例地址 |
| `pod` | 可选 | Pod 名称 |
| `severity` | 可选 | 兼容现有值，不作为唯一等级标准 |

### 8.2 兼容映射

当缺少 `service` 时，按租户规则依次将 `app` 或 `job` 映射为规范服务名。若仍无法获得服务、实例、Pod 或 job 等任何目标标识，则正常通知原始告警，但不启动完整诊断，并标记 `DEGRADED`。

## 9. Service Registry Lite

没有 CMDB 时，系统必须维护最小服务映射，禁止 Agent 自行猜测 CLS Topic。

```text
ServiceMapping
- tenant_id
- service_name
- environment
- prometheus_label_selectors
- cls_region
- cls_logset_id
- cls_topic_id
- cls_query_template
- contact_group_id
- enabled
```

找不到映射时：

1. 原始告警正常通知。
2. 仅查询能够确定的数据源。
3. 报告明确标记“缺少服务与日志主题映射”。
4. 不跨 Topic 或跨租户扩大查询范围。

## 10. 告警与 Incident

### 10.1 Webhook

系统支持 Alertmanager 的 firing、resolved、分组告警、重复投递和部分实例恢复。

处理顺序：

1. 识别租户并验证 Token、签名或 mTLS。
2. 校验 Payload、请求大小和必要字段。
3. 使用 fingerprint 和 groupKey 执行幂等处理。
4. 在同一数据库事务中写入 Alert、Incident 和 Outbox。
5. 数据库提交成功后返回 `2xx`。
6. 不在 Webhook 请求内执行通知或 AI 诊断。

### 10.2 幂等键

```text
Alert：tenant_id + fingerprint
Incident：tenant_id + alertmanager_group_key
事件：tenant_id + fingerprint + status + startsAt/endsAt
自动诊断：tenant_id + incident_id + workflow_version
```

### 10.3 生命周期

```text
OPEN → INVESTIGATING → RESOLVED → CLOSED
```

同组仍存在 firing 告警时，不得因单个 Alert resolved 而关闭整个 Incident。

## 11. 自动诊断策略

v2.0 首期只支持自动触发。所有符合条件的新 firing Incident 均进入策略判断。

推荐初始配置：

```yaml
auto_diagnosis:
  enabled: true
  exclusions:
    - Watchdog
    - InfoInhibitor
  limits:
    per_service_concurrency: 1
    per_tenant_concurrency: 2
    global_concurrency: 5
    cooldown_minutes: 10
    max_duration_seconds: 300
    max_agent_steps: 8
    max_tool_calls: 15
```

这些是保守启动值，不代表已验证的容量结论。

以下情况只通知、不启动完整诊断：

- 告警已经 resolved。
- 命中排除规则或维护窗口。
- 同一 Incident 已有运行任务。
- 无任何可识别目标。
- 租户超过并发、成本或每日调用配额。
- 系统进入过载保护状态。

## 12. 诊断 Workflow

### 12.1 状态机

```text
PENDING
→ COLLECTING_CONTEXT
→ PLANNING
→ EXECUTING
→ VALIDATING
→ GENERATING_REPORT
→ COMPLETED
```

异常状态：

```text
DEGRADED / FAILED / CANCELLED / TIMEOUT
```

### 12.2 确定性基础采集

Workflow 默认采集：

1. 告警完整 labels、annotations 和时间范围。
2. Prometheus 当前值和告警前后趋势。
3. Service Registry Lite 中的服务映射。
4. 对应 CLS Topic 的错误及警告日志。
5. 各数据源健康状态。

由于首期没有 CMDB 和发布平台，报告不得声称已经检查服务负责人、拓扑或发布变更。

### 12.3 受限 Agent

Agent 可以提出假设、选择补充查询、调整关键词及时间范围、关联指标和日志。Agent 不得：

- 任意访问未授权的 Topic、租户或数据源。
- 直接拼接无约束 Shell、SQL 或写操作。
- 绕过步骤数、工具数、时间和 Token 上限。
- 直接将候选根因标记为已确认根因。

### 12.4 上下文工程、工具循环与模型路由规范

为消除 v1.x Plan-Execute-Replan 的上下文断裂与静默失败问题，v2.0 诊断执行必须满足：

1. **结构化上下文传递**：Executor 每次执行必须接收结构化的 `IncidentContext`（告警核心标签、受影响服务、时间窗口）、已采集的 `EvidenceSummary` 及前序步骤结构化输出，禁止孤立执行单句步骤描述。
2. **受限多轮工具循环**：单个诊断步骤内允许 Agent 按需执行多轮工具调用（如先查服务映射再查日志），但受单步工具调用次数上限、全局 `max_tool_calls` 与 `max_duration_seconds` 强约束；禁止硬编码单轮调用导致丢弃后续 `tool_calls`。
3. **无损证据摘要替代硬截断**：评估/重规划节点禁止对工具输出执行 `[:300]` 类粗暴字符截断，必须基于结构化 Evidence 摘要与引用 ID 进行决策。
4. **按需 RAG 检索时机**：禁止在未知告警详情前对通用 Prompt 执行向量检索；知识库检索仅在完成基础采集、识别出 `alertname`、`service` 或明确错误特征后触发。
5. **统一 LLM 工厂与角色路由**：所有节点统一通过 `LLMFactory` 获取客户端，禁止在节点函数内零散实例化模型；支持按角色独立配置模型与超时策略（如规划/根因总结使用强推理模型，工具执行/分类使用低延迟模型），并统一处理超时重试与降级。
6. **MCP 与外部工具统一降级**：所有外部数据源（Prometheus、CLS、MCP、RAG）均须经由 Tool Gateway 统一封装超时、重试与错误结构化返回；任一非关键数据源故障时记录 `collection_status=FAILED` 并继续降级诊断，不得中断整个 Workflow。

## 13. 腾讯云 CLS 接入

### 13.1 权限

- 使用租户独立的腾讯云子账号或角色。
- 仅授予目标 Logset/Topic 的只读查询权限。
- 密钥存入 Secret Manager 并支持轮换。
- 生产环境禁止加载 Mock CLS Connector。

### 13.2 查询能力

P0 支持：

- 指定时间范围查询。
- 按服务、实例、Pod 和日志等级过滤。
- 关键词搜索。
- 错误数量和模式聚合。
- 返回数量上限。
- 敏感字段脱敏。

每次查询保存 Region、Logset、Topic、查询语句、时间范围、返回条数、状态及摘要。

## 14. 证据与报告

### 14.1 Evidence

```text
Evidence
- id
- tenant_id
- run_id
- source_type
- source_name
- query_parameters
- time_range
- observed_at
- collection_status
- summary
- raw_result_reference
```

### 14.2 报告结构

1. 事件摘要。
2. 已确认事实。
3. Prometheus 指标分析。
4. 腾讯云 CLS 日志分析。
5. 候选根因与置信度。
6. 已排除假设。
7. 未验证项。
8. 影响范围。
9. 处置建议。
10. Evidence ID 列表。

处置建议分为“立即检查”“建议处置”“高风险操作”。系统只展示建议，不提供执行入口。

### 14.3 知识库（RAG）与文档治理规范

为满足生产级运维知识检索与多租户隔离，知识库子系统必须满足：

1. **文档生命周期与异步索引**：
   - 文档上传仅写入持久化存储与数据库元数据，并投递异步索引任务（禁止在 HTTP 请求线程同步阻塞执行 Embedding 与向量写入）。
   - 记录文档索引状态（`PENDING` / `INDEXING` / `READY` / `FAILED`）与错误信息，禁止吞掉索引异常后仍返回成功。
   - 支持文档列表查询、内容哈希幂等去重、更新重建以及**删除文档同步删除对应向量分片**。
2. **多租户与元数据隔离**：
   - 每个向量分片必须携带 `tenant_id`、服务标识、文档版本等元数据；所有检索必须在服务端强制注入 `tenant_id` 过滤表达式，禁止跨租户召回。
3. **运维场景混合检索与重排**：
   - 针对错误码、指标名、服务名等精确词匹配需求，采用 **Hybrid Search（关键词/BM25 稀疏检索 + 稠密向量检索）**，叠加 Reranker 重排与最低相关性阈值过滤；未达阈值时返回空结果而非强行拼凑噪音文档。
4. **存储安全约束**：
   - 严禁应用启动时因维度或 Schema 差异自动执行 `drop_collection` 删除生产向量数据；Schema 变更必须通过显式迁移脚本执行。

### 14.4 OnCall 智能对话助手（兼容演进约束）

保留现有运维问答对话能力作为辅助入口（P1 持续演进），但必须完成以下生产化整改：

- 会话状态迁移至持久化 Checkpointer（PostgreSQL/Redis），禁止使用进程内 `MemorySaver`。
- 系统提示词仅在会话初始化或模型调用层注入一次，禁止每轮向历史消息重复追加 `SystemMessage`。
- 启用消息窗口裁剪策略（保留系统提示与最近有效轮次，避免截断工具调用对）。
- 历史记录查询严格区分 `user`、`assistant`、`tool` 角色；SSE 流式响应按契约透传 `tool_call` 状态事件。
- 复用统一认证、RBAC、租户隔离与 Tool Gateway 只读权限控制。

## 15. 通知策略

### 15.1 渠道

- 飞书自定义机器人：所有告警和诊断结果的基础渠道。
- 腾讯云短信 SMS：使用审核通过的通知类签名与模板。
- 腾讯云语音消息 VMS：使用审核通过的语音通知模板。

短信、语音服务未开通或模板未审核通过时，不得宣称渠道可用。

### 15.2 联系人

P0 由租户管理员维护静态联系人组：

```text
ContactGroup
- tenant_id
- name
- phone_numbers
- enabled
- escalation_order
```

联系人变更必须审计。手机号加密存储，页面和日志默认脱敏。

### 15.3 升级规则

```text
默认：飞书
severity=warning：飞书 + 短信
severity=critical：飞书 + 短信 + 电话
severity 缺失或未知：仅飞书
```

因 severity 尚无正式规范，电话不得默认覆盖所有告警，以避免电话风暴。管理员可按租户覆盖规则。

所有渠道支持限流、退避重试、结果记录、死信和人工重放。原始告警、诊断报告和恢复通知应分别记录。

## 16. 成本与过载保护

即使业务预算暂未确定，也必须配置：

- 租户每日诊断次数上限。
- 租户及全局并发上限。
- 单次最大步骤、工具调用、时间和 Token。
- 模型每日软限制与硬限制。

达到软限制时通知管理员；达到硬限制时停止 Agent 扩展查询，保留基础证据采集并生成降级报告。

## 17. 安全与工程基线要求

### 17.1 生产安全要求

- Webhook 使用租户独立 Token、签名或 mTLS，并支持来源限制。
- Web 管理接口使用统一认证、RBAC和租户隔离。
- 飞书 Webhook、腾讯云密钥及数据源凭证禁止写入代码和普通配置文件。
- 日志和审计记录不得输出完整密钥、Webhook 或手机号。
- 工具默认只读并遵守最小权限。
- 生产环境启动时检查并拒绝 Mock Connector。
- 所有跨租户访问必须被服务端拒绝并记录审计事件。

### 17.2 v1 遗留高危缺陷整改红线

- **消除任意目录遍历风险**：下线无路径白名单的任意目录索引接口（如 `/api/index_directory`），知识库录入仅允许通过受控文件上传或经服务端白名单校验的同步任务执行。
- **严禁生产日志泄露堆栈变量**：文件日志必须关闭 `diagnose=True`（仅限本地开发环境按需开启），防止异常栈帧中的 API Key、配置对象或用户敏感数据落盘。
- **收紧 CORS 策略**：生产环境禁止同时配置 `allow_origins=["*"]` 与 `allow_credentials=True`，必须使用显式允许域名列表。
- **消除导入期强副作用**：Milvus、LLM、MCP 等外部资源禁止在 Python 模块 `import` 阶段发起网络连接或阻断进程启动，必须通过懒加载与依赖注入管理生命周期，确保 `alert-gateway` 零依赖 AI/向量组件。
- **真实健康探活**：`/health/live` 仅检查进程存活；`/health/ready` 必须对 PostgreSQL、RabbitMQ、Milvus 等依赖执行真实网络探活（禁止仅检查本地内存连接字典），且按进程职责区分强依赖与可降级依赖。

## 18. 内部运行目标

以下为试运行目标，不是已验证或对外承诺的 SLA：

| 指标 | 初始目标 |
|---|---:|
| 已返回 `2xx` 的告警丢失数 | 0 |
| Alertmanager Webhook P95 | 小于1秒 |
| 原始飞书通知 P95 | 小于30秒 |
| 自动诊断进入执行状态 P95 | 小于60秒 |
| 单次诊断默认超时 | 5分钟 |
| 原始告警通知成功率 | 不低于99.9% |
| 报告重要结论 Evidence 覆盖率 | 100% |

试运行后再依据实际告警量、延迟和供应商能力制定正式 SLA。

## 19. 核心数据模型

```text
Tenant
TenantIntegration
ServiceMapping
ContactGroup
Incident
Alert
DiagnosisRun
DiagnosisStep
ToolInvocation
Evidence
DiagnosisReport
Notification
OutboxEvent
AuditLog
```

PostgreSQL 是业务状态的事实源；RabbitMQ 负责异步传递，不作为唯一状态存储；Milvus 只保存知识向量，不保存 Incident 或诊断主状态。

## 20. 核心 API

```text
POST /api/v2/integrations/alertmanager/{integration_key}

GET  /api/v2/incidents
GET  /api/v2/incidents/{id}
GET  /api/v2/diagnosis-runs/{id}
GET  /api/v2/diagnosis-runs/{id}/events
POST /api/v2/diagnosis-runs/{id}/cancel
POST /api/v2/diagnosis-runs/{id}/retry
GET  /api/v2/evidence/{id}

GET  /api/v2/integrations/health
GET  /health/live
GET  /health/ready
```

`retry` 和 `cancel` 属于任务管理能力，不等同于用户手动创建新的诊断任务。

### 20.1 接口契约与工程规范

- 所有 v2 API 统一采用 `snake_case` 字段命名，消除 v1 中 `Id`/`sessionId`/`session_id` 混用问题。
- 统一使用标准 HTTP 状态码（`2xx`/`4xx`/`5xx`）与结构化错误体（`code`、`message`、`request_id`、`details`），禁止业务异常返回 HTTP 200。
- 所有 I/O 密集型接口（文件上传索引、数据源查询、Webhook 入库）必须全链路异步非阻塞执行。

## 21. 系统自身可观测性与质量门禁

### 21.1 运行监控指标

必须监控：

- Webhook 接收量、失败率和最后成功时间。
- 告警重复率和 Incident 聚合数。
- Outbox、RabbitMQ和死信积压。
- 飞书、SMS、VMS成功率和延迟。
- 诊断成功率、降级率、超时率和耗时。
- Prometheus、CLS、Milvus和LLM健康状态。
- 工具调用错误率。
- Token、模型成本及租户配额使用率。
- 告警已接收但未产生原始通知的差异数量。

### 21.2 Agent 链路追踪（Tracing）与离线评测（Eval）

1. **全链路 Tracing**：接入 OpenTelemetry / Langfuse（或兼容观测后端），为每次 `DiagnosisRun` 生成唯一 `trace_id`，完整记录每个 Workflow 节点、LLM 调用（模型、延迟、Prompt/Completion Token、估算成本）及每次 ToolInvocation 的入参摘要与状态。
2. **自动化测试基线**：建立 `tests/` 自动化测试目录，覆盖幂等去重、多租户隔离、Tool Gateway 权限拦截、Evidence Validator 校验、通知重试/升级及 API 鉴权，纳入 CI 门禁。
3. **离线故障回放评测（Golden Dataset）**：维护脱敏的历史故障回放评测集，对 Prompt、模型或检索策略变更执行自动化回归评测（评估工具选择准确率、Evidence 引用覆盖率、幻觉率与端到端延迟）。

## 22. 交付阶段

### M0：安全止血、工程解耦与 v1 核心缺陷修复

- 下线任意路径遍历接口、关闭生产日志 `diagnose=True`、收紧 CORS、禁止启动期自动 `drop_collection`。
- 消除导入期 Milvus/Embedding 强副作用，拆分 `/health/live` 与 `/health/ready` 真实探活。
- 统一 `LLMFactory` 与配置体系，清理冗余死代码，修复 RAG Chat `SystemMessage` 重复注入与消息裁剪失效问题。
- 修复 AIOps Executor 上下文断裂与单轮工具限制，完善 MCP 统一降级与异步 I/O。

### M1：可靠告警与多租户

- Tenant、Alert Gateway、Incident、Outbox、RabbitMQ。
- firing/resolved、幂等和数据隔离。
- 飞书原始告警通知。

### M2：真实诊断

- Service Registry Lite。
- Prometheus Query API。
- 腾讯云 CLS 真实查询。
- 自动 Diagnosis Workflow 和基础报告。

### M3：Hybrid Agent 与证据

- 受限 Agent、Tool Gateway、Evidence Validator。
- 报告引用、限额、超时和降级。

### M4：通知升级与生产验收

- 腾讯云 SMS、VMS、联系人组和升级策略。
- 重试、死信、审计、安全测试和压测。

## 23. P0 验收标准

1. 至少两个测试租户使用不同凭证接入，数据和通知渠道完全隔离。
2. firing、重复 firing、部分 resolved、全部 resolved 均正确处理。
3. 数据库提交失败时不返回成功；已返回成功的告警不会丢失。
4. 同一 Incident 不会并发创建重复自动诊断任务。
5. Prometheus 和 CLS 查询均使用对应租户的真实只读配置。
6. 缺少 ServiceMapping 时不会查询错误的 CLS Topic。
7. 生产模式无法加载 Mock Connector。
8. LLM、Milvus、Prometheus或CLS不可用时，原始飞书告警仍能送达。
9. 飞书、SMS、VMS发送支持重试、限流、状态记录和死信。
10. SMS/VMS未开通或模板未审核时，系统明确显示不可用原因。
11. Agent达到时间、步骤、工具或Token上限后正常降级。
12. 报告的重要结论关联真实 Evidence ID。
13. 缺少数据时报告明确标记未验证项，不编造CMDB或发布信息。
14. 系统只输出处置建议，不存在生产变更执行入口。
15. 跨租户数据、凭证、知识库和工具访问测试全部被拒绝。
16. 所有配置变更、工具调用和通知结果均可审计。
17. 生产日志无栈帧变量泄露（`diagnose=False`），且不存在未受控任意路径索引入口。
18. Milvus/LLM 宕机时 `alert-gateway` 可独立启动并正常转发原始告警；`/health/ready` 真实反映依赖连通性。
19. 知识库文档上传异步索引、失败可观测、删除同步清理向量，且启动期永不自动 `drop_collection`。
20. Agent 执行全链路具备 `trace_id` 追踪（含步骤耗时、工具状态与 Token 统计），并具备自动化单测与故障回放评测基线。

## 24. 后续需求

- 用户手动创建诊断任务。
- 飞书应用机器人交互与认领。
- 正式告警等级规范。
- 值班排班系统、CMDB和发布平台接入。
- 诊断报告人工评价和质量闭环。
- 经单独立项评审后的低风险自动处置能力。
