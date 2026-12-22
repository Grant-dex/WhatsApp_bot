# WhatsApp-bot 多租户服务端
# 需要 Python（后端）+ Node（每个租户一个 WhatsApp bridge 进程）
FROM node:22-bookworm-slim AS bridge
WORKDIR /bridge
COPY bridge/package.json bridge/package-lock.json ./
# 安装失败就让构建失败。以前这一步在没有 npm 的镜像里执行，错误被忽略，
# 镜像能启动，但永远连不上 WhatsApp。
RUN npm ci --omit=dev --no-audit --no-fund

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 运行 bridge 需要 node
COPY --from=bridge /usr/local/bin/node /usr/local/bin/node

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 需要售前助手时：docker compose build --build-arg AGENT=1，并把模型放进 data/ 目录
ARG AGENT=0
COPY requirements-gas-*.txt ./
RUN if [ "$AGENT" = "1" ]; then pip install --no-cache-dir -r requirements-gas-v7.txt; fi

COPY . .
COPY --from=bridge /bridge/node_modules ./bridge/node_modules

RUN useradd -m -u 10001 app \
    && mkdir -p /data \
    && chown -R app:app /app /data

USER app

EXPOSE 8000
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"

# 数据（accounts.db、各租户目录、bridge 会话）全部落在 /data
CMD ["python", "src/web_main.py", "--host", "0.0.0.0", "--port", "8000", "--data-dir", "/data", "--no-browser"]
