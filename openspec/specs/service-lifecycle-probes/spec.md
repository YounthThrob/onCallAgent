# service-lifecycle-probes Specification

## Purpose
确保服务在模块导入与进程启动阶段不因非核心 AI 或向量库依赖不可用而崩溃，并提供区分存活与真实就绪状态的健康检查探针。

## Requirements

### Requirement: 消除模块导入期外部依赖副作用
Importing application modules MUST NOT open network connections to Milvus, DashScope, or MCP servers, and MUST NOT raise configuration errors during module import.

#### Scenario: 无网络且未配置 API Key 时导入核心服务模块
- **WHEN** 测试或网关进程在未启动 Milvus 且未设置 `DASHSCOPE_API_KEY` 的环境下导入 `app.main`
- **THEN** 模块导入成功且不触发任何网络请求或 `ValueError`

### Requirement: 非核心依赖故障不阻断主服务启动
The FastAPI application MUST start successfully even when Milvus is unreachable, marking the vector store dependency as degraded rather than crashing process startup.

#### Scenario: Milvus 宕机时启动应用
- **WHEN** Milvus 端口不可达时启动 `uvicorn app.main:app`
- **THEN** 服务正常监听端口，`GET /health/live` 返回 HTTP `200`

### Requirement: 提供真实网络探活的存活与就绪探针
The system MUST expose `GET /health/live` for liveness and `GET /health/ready` for readiness, where readiness executes an actual network RPC against Milvus (e.g., `utility.has_collection` with timeout) rather than checking local connection registries.

#### Scenario: 启动后 Milvus 突然中断
- **WHEN** 服务已成功连接 Milvus 后 Milvus 容器停止，随后客户端请求 `GET /health/ready`
- **THEN** 探针执行真实 RPC 检测失败并在超时内返回 HTTP `503`，响应体标明 `milvus.status = "unhealthy"`
