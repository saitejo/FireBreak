# Build the public website from the lockfile.
FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/vite.config.ts frontend/tsconfig.json frontend/tsconfig.app.json frontend/tsconfig.node.json ./
COPY frontend/src/ src/
COPY frontend/public/ public/
RUN npm run build

# Single-process gateway or website. Only the new service is copied.
FROM python:3.13-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data FB_MODE=site PORT=8000
WORKDIR /app
COPY deploy/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && groupadd --gid 10001 firebreak \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin firebreak \
    && mkdir -p /data && chown 10001:10001 /data && chmod 0700 /data
COPY backend/__init__.py backend/gateway.py backend/ledger.py backend/security.py backend/refunds.py backend/intake.py backend/actions.py backend/tool_router.py backend/mcp_proxy.py backend/merkle.py backend/storage.py backend/preflight.py backend/normalize.py backend/runtime_ingress.py backend/external_scorer.py backend/dual_channel.py backend/output_shield.py backend/autodiscovery.py backend/redteam.py backend/mutators.py backend/redteam_trainer.py backend/llm_proxy.py backend/
COPY sdk/ sdk/
COPY backend/operator/ backend/operator/
COPY --from=web /web/dist/ frontend/dist/
USER 10001:10001
EXPOSE 8000
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/ready', timeout=3).read()"
CMD ["sh", "-c", "umask 077; exec uvicorn backend.gateway:app --host 0.0.0.0 --port \"$PORT\" --workers 1 --no-proxy-headers"]
