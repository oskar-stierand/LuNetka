FROM python:3.12-slim

# iputils-ping for ICMP pollers; curl for healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends \
    iputils-ping curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY frontend ./frontend
# Baked-in default config; override by mounting your own at /app/config.yaml
COPY config.example.yaml ./config.yaml

ENV CONFIG_PATH=/app/config.yaml
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s \
  CMD curl -fsS http://localhost:8080/api/healthz || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8080"]
