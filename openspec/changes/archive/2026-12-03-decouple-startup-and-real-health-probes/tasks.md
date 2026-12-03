# Tasks

## 1. 消除导入期副作用

- [x] 1.1 改造 `app/services/vector_embedding_service.py`，延迟校验 `DASHSCOPE_API_KEY` 与初始化 `OpenAI` 客户端至首次调用
- [x] 1.2 改造 `app/services/vector_store_manager.py`，移除 `__init__` 中的自动 Milvus 连接，改为首次访问 `get_vector_store()` 时懒加载
- [x] 1.3 更新 `app/main.py` `lifespan`，将启动期 `milvus_manager.connect()` 改为容错预热（失败记 warning 不阻断启动）

## 2. 实现真实健康探针

- [x] 2.1 修复 `app/core/milvus_client.py` 的 `health_check()`，使用带超时的真实 Milvus RPC 探活替代 `connections.list_connections()`
- [x] 2.2 在 `app/api/health.py` 实现 `GET /health/live` 与 `GET /health/ready`，并确保路由路径与文档一致

## 3. 自动化验证

- [x] 3.1 编写单元测试验证无 Milvus / 无 API Key 环境下可正常导入并启动 FastAPI，且模拟 Milvus 断连后 `/health/ready` 返回 `503`
