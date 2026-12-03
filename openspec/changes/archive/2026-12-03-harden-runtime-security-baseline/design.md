# Design

## Context

当前 v1 代码存在四项直接阻断生产上线的安全与数据安全红线：`app/api/file.py` 的 `/api/index_directory` 无路径限制、`app/utils/logger.py` 写死 `diagnose=True`、`app/main.py` CORS 全放开且开启凭证、`app/core/milvus_client.py` 维度不匹配即 `drop_collection`。

## Goals / Non-Goals

**Goals:**
- 以最小改动消除四项高危安全与数据销毁风险；
- 保持本地开发体验（`DEBUG=true` 时可显式放宽本地 origin）。

**Non-Goals:**
- 不在本 change 内实现完整 JWT/RBAC 认证（归属 `enforce-tenant-rbac-and-api-contract`）；
- 不在本 change 内重构异步文件索引（归属 `upgrade-tenant-rag-async-hybrid-search`）。

## Decisions

1. **直接移除 `/api/index_directory` 路由**：目录批量初始化应改为离线 CLI 脚本，不通过 HTTP 暴露。
2. **日志脱敏过滤器**：在 `app/utils/logger.py` 增加 Loguru `patcher` 对常见密钥前缀（`sk-`、`Bearer `、手机号）做正则掩码，并将文件 sink 的 `diagnose` 改为 `config.debug`。
3. **显式 CORS 配置**：在 `Settings` 中新增 `cors_allowed_origins: list[str] = ["http://localhost:9900"]`，若包含 `*` 则强制 `allow_credentials=False`。
4. **维度不匹配快速失败**：将 `milvus_client.py` 的 `drop_collection` 替换为抛出 `RuntimeError("Collection vector dim mismatch; run explicit migration script")`。

## Risks / Trade-offs

- 若历史脚本依赖 `POST /api/index_directory`，需改用 `POST /api/upload` 或离线脚本；
- 关闭 `diagnose=True` 后生产排障需依赖结构化上下文日志而非自动栈帧变量转储，这是必要的安全权衡。
