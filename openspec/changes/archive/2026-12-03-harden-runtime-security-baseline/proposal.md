# Proposal

## Why

**安全运维工程师**可以**在移除任意目录索引入口、关闭生产日志栈帧变量输出并收紧跨域策略后运行服务**，从而**消除路径遍历、凭证泄露与跨站攻击风险**。

当前 v1 代码存在三处高危安全基线缺陷（对应 PRD-v2.0 §17.2 与里程碑 M0）：
1. `POST /api/index_directory` 直接信任外部传入的 `directory_path`，存在任意目录遍历并索引敏感文件的风险；
2. `app/utils/logger.py` 文件日志硬编码 `diagnose=True`，异常时会把栈帧中的 `api_key` 等敏感变量落盘；
3. `app/main.py` 同时配置 `allow_origins=["*"]` 与 `allow_credentials=True`。

## What Changes

- 下线无路径白名单校验的 `POST /api/index_directory` 接口；
- 在 `app/utils/logger.py` 中将文件日志 `diagnose` 与 `config.debug` 绑定（非 debug 模式强制为 `False`），并对已知敏感字段增加脱敏过滤；
- 在 `app/config.py` 新增 `cors_allowed_origins` 配置，并在 `app/main.py` 中禁止生产环境使用通配符 `*` 搭配 `allow_credentials=True`；
- 在 `app/core/milvus_client.py` 中移除启动期检测到向量维度不匹配时自动执行 `utility.drop_collection()` 的高危逻辑，改为抛出显式迁移异常。

## Capabilities

### New Capabilities
- `security-baseline`: 运行时安全基线，覆盖受控目录索引下线、生产日志防变量泄露、严格 CORS 配置与禁止启动期自动删库保护。

### Modified Capabilities
<!-- 无既有 capability 变更 -->

## Impact

- 影响文件：`app/api/file.py`、`app/utils/logger.py`、`app/config.py`、`app/main.py`、`app/core/milvus_client.py`
- 破坏性变更：移除 `POST /api/index_directory`；生产模式若未配置 `CORS_ALLOWED_ORIGINS` 将默认拒绝跨域凭证请求
- 里程碑：M0（安全止血）
