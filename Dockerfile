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

# iputils-ping for ICMP checks; curl for the healthcheck; iperf3 for link
# speed tests; iw for the negotiated Wi-Fi rate when the host itself is on Wi-Fi
RUN apt-get update && apt-get install -y --no-install-recommends \
    iputils-ping curl ca-certificates iperf3 iw \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY --from=frontend /src/dist ./frontend/dist

# The server runs as an unprivileged user, uid/gid 568 like TrueNAS's "apps".
# The entrypoint drops from root to it (see deploy/docker-entrypoint.sh); the
# TrueNAS catalog app starts as it directly. /data belongs to it, so a new
# named volume is writable.
RUN groupadd --gid 568 lunetka \
    && useradd --uid 568 --gid 568 --no-create-home --home-dir /tmp \
       --shell /usr/sbin/nologin lunetka \
    && mkdir -p /data && chown 568:568 /data
COPY deploy/docker-entrypoint.sh /usr/local/bin/lunetka-entrypoint

# No config is baked in: on first start LuNetka shows the setup screen.
# config.yaml and secrets.yaml live in the /data volume.
# LUNETKA_PORT / LUNETKA_HOST: where LuNetka listens. With `network_mode: host`
# (needed for LAN discovery) Docker port mapping does not apply, so the port
# must be set here. The default 8467 is deliberately not the crowded 8080.
# LUNETKA_VERSION: set by the release workflow (shown in /api/healthz).
ARG LUNETKA_VERSION=dev
ENV DATA_DIR=/data \
    LUNETKA_VERSION=$LUNETKA_VERSION \
    LUNETKA_PORT=8467 \
    LUNETKA_HOST=0.0.0.0 \
    LUNETKA_INSTALL=docker
VOLUME /data
EXPOSE 8467
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s \
  CMD h="${LUNETKA_HOST:-0.0.0.0}"; case "$h" in 0.0.0.0|::|"") h=127.0.0.1 ;; *:*) h="[$h]" ;; esac; \
      curl -fsS "http://$h:${LUNETKA_PORT}/api/healthz" || exit 1

# The entrypoint execs the command, and the shell form of CMD execs uvicorn,
# so uvicorn ends up as PID 1 (it gets SIGTERM directly and shuts down cleanly).
ENTRYPOINT ["/usr/local/bin/lunetka-entrypoint"]
CMD exec uvicorn backend.main:app --host "$LUNETKA_HOST" --port "$LUNETKA_PORT"
