# Tasks

## 1. 凭证管理与禁 Mock 启动守卫

- [ ] 1.1 实现 `app/core/secrets.py` 支持从环境变量/Secret Manager 读取租户数据源只读凭证，严禁明文打印
- [ ] 1.2 实现 `app/adapters/factory.py` 及 `APP_ENV=production` 禁 Mock 启动校验

## 2. 真实 Prometheus 与 CLS 只读适配器

- [ ] 2.1 实现 `app/adapters/prometheus.py`（异步 `query` / `query_range`、时间跨度上限校验、错误结构化返回）
- [ ] 2.2 添加 `tencentcloud-sdk-python-cls` 依赖并实现 `app/adapters/tencent_cls.py`（`asyncio.to_thread` 包装、授权 Topic 校验、行数上限、敏感字段脱敏）
- [ ] 2.3 实现 `GET /api/v2/integrations/health` 聚合租户数据源真实健康状态

## 3. 自动化验证

- [ ] 3.1 编写测试验证生产模式拒绝 Mock 启动、Prometheus 超时/错误结构化返回、CLS 敏感字段脱敏与行数上限生效
