# --- build the dashboard ---------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- API + dashboard in one image -------------------------------------------------
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ backend/
COPY sdk/ sdk/
COPY --from=web /web/dist frontend/dist
RUN mkdir -p /data && useradd -m firebreak && chown -R firebreak /data /app
EXPOSE 8000
# Railway mounts the volume at /data owned by root, after the image is built. Start as root
# only long enough to hand that directory to the app user, then drop privileges for good.
CMD ["sh", "-c", "chown -R firebreak /data && exec setpriv --reuid=firebreak --regid=firebreak --init-groups uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
