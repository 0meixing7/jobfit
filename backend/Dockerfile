# JobFit 后端镜像（Railway / Fly / 任意容器平台通用）
# 构建上下文 = jobfit/backend
#   docker build -t jobfit-api jobfit/backend
#   docker run -p 8000:8000 -e AUTH_MODE=dev jobfit-api
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY jobfit_api ./jobfit_api
COPY scripts ./scripts

# 容器里用 sqlite 时把库放在 /data（Fly 挂 volume 到此目录才持久化）；
# 生产建议直接用 JOBFIT_DATABASE_URL 指向 Postgres。
ENV JOBFIT_DATABASE_URL=sqlite+pysqlite:////data/jobfit.db
RUN mkdir -p /data

EXPOSE 8000

# 平台注入 $PORT 时必须监听 0.0.0.0；--proxy-headers 让 X-Forwarded-* 生效
CMD ["sh", "-c", "uvicorn jobfit_api.asgi:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips=*"]
