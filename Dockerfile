# ---- frontend build ----
# Static output, so it is built once on the build machine's own platform even
# for a multi-arch image (no slow emulated npm).
FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- runtime ----
FROM python:3.12-slim

# iputils-ping for ICMP checks; curl for the healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends \
    iputils-ping curl ca-certificates iperf3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY --from=frontend /src/dist ./frontend/dist
COPY config.example.yaml ./

# No config is baked in: on first start LuNeta shows the setup screen.
# config.yaml and secrets.yaml live in the /data volume.
# LUNETA_PORT / LUNETA_HOST: where LuNeta listens. With `network_mode: host`
# (needed for LAN discovery) Docker port mapping does not apply, so the port
# must be set here. The default 8467 is deliberately not the crowded 8080.
# LUNETA_VERSION: set by the release workflow (shown in /api/healthz).
ARG LUNETA_VERSION=dev
ENV DATA_DIR=/data \
    LUNETA_VERSION=$LUNETA_VERSION \
    LUNETA_PORT=8467 \
    LUNETA_HOST=0.0.0.0
VOLUME /data
EXPOSE 8467
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s \
  CMD curl -fsS "http://127.0.0.1:${LUNETA_PORT}/api/healthz" || exit 1

# Shell form so the variables are expanded; `exec` keeps uvicorn as PID 1
# (it gets SIGTERM directly and shuts down cleanly).
CMD exec uvicorn backend.main:app --host "$LUNETA_HOST" --port "$LUNETA_PORT"
