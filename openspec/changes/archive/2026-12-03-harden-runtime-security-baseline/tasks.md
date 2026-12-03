# Tasks

## 1. 移除高危目录索引与自动删库逻辑

- [x] 1.1 在 `app/api/file.py` 中移除 `POST /api/index_directory` 路由及其相关未引用辅助代码
- [x] 1.2 在 `app/core/milvus_client.py` 中移除 `utility.drop_collection` 自动删表逻辑，改为记录错误日志并抛出显式 `RuntimeError`

## 2. 加固日志脱敏与 CORS 配置

- [x] 2.1 在 `app/utils/logger.py` 中将文件输出 `diagnose` 改为 `config.debug`，并添加敏感凭证正则掩码 patcher
- [x] 2.2 在 `app/config.py` 新增 `cors_allowed_origins` 配置并在 `app/main.py` 中禁止 `*` 与 `allow_credentials=True` 同时生效

## 3. 自动化验证

- [x] 3.1 编写单元测试验证 `/api/index_directory` 不可访问、维度不匹配不触发 `drop_collection`、生产日志不落盘明文凭证及 CORS 配置校验
