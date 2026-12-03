# 单仓库多入口生产镜像（支持 alert-gateway / outbox-relay / notification-worker / diagnosis-worker / web-api）
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production

WORKDIR /app

COPY pyproject.toml README.md ./
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
COPY static ./static
COPY scripts ./scripts

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir .

EXPOSE 9900

# 默认启动 web-api；部署不同角色时通过 command 覆盖入口
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "9900"]
