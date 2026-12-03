# security-baseline Specification

## Purpose
定义系统运行时的基础安全防线，防止任意路径遍历读取、生产日志泄露敏感凭证、不安全跨域配置以及启动期误删向量库数据。

## Requirements

### Requirement: 禁用未受控任意目录索引入口
The system MUST NOT expose an unauthenticated or unvalidated endpoint that indexes arbitrary host filesystem directories.

#### Scenario: 请求已下线的目录索引接口
- **WHEN** 客户端向 `POST /api/index_directory` 发起请求
- **THEN** 系统返回 HTTP `404` 或 `410`，且不读取服务器文件系统任何目录

### Requirement: 生产日志禁止输出栈帧局部变量
The logging subsystem MUST set `diagnose=False` on file sinks whenever `config.debug` is `False`, and MUST mask API keys and bearer tokens before persisting logs.

#### Scenario: 生产模式下发生未捕获异常
- **WHEN** `config.debug` 为 `False` 且处理请求时抛出包含 `api_key` 局部变量的异常
- **THEN** 写入 `logs/app_*.log` 的错误日志包含堆栈追踪但不包含局部变量明文值

### Requirement: 生产环境收紧 CORS 策略
The HTTP server MUST configure `allow_origins` from an explicit whitelist (`config.cors_allowed_origins`) and MUST reject startup or disable `allow_credentials` if wildcard `*` is configured in non-debug mode.

#### Scenario: 生产环境未配置显式来源白名单
- **WHEN** `config.debug` 为 `False` 且使用默认 `CORS_ALLOWED_ORIGINS` 配置启动服务
- **THEN** CORS 中间件不会同时启用 `allow_origins=["*"]` 与 `allow_credentials=True`

### Requirement: 禁止启动期自动删除 Milvus Collection
The Milvus client MUST NOT automatically call `utility.drop_collection` when an existing collection vector dimension mismatches configuration.

#### Scenario: 向量维度配置与现有 Collection 不一致
- **WHEN** 系统连接 Milvus 发现 `biz` collection 的向量维度与 `VECTOR_DIM` 不匹配
- **THEN** 系统保留现有 collection 不执行删除，并抛出包含显式迁移指引的 `RuntimeError`
