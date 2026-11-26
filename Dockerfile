# ==============================================================================
# Nexus Discord Event Bot - Production Docker Image
# Multi-stage, non-root container with built-in Python HTTP healthcheck
# ==============================================================================

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    HEALTH_SERVER_PORT=8080 \
    HEALTH_SERVER_HOST=0.0.0.0

WORKDIR /app

# Dedicated non-root application user
RUN groupadd -g 10001 nexus && \
    useradd -u 10001 -g nexus -s /bin/bash -m nexus

# Copy prebuilt virtual environment and application source code
COPY --from=builder /opt/venv /opt/venv
COPY --chown=nexus:nexus . .

# Ensure runtime directories exist with correct ownership (also seeds named volumes)
RUN mkdir -p /app/logs /app/data && chown -R nexus:nexus /app

USER nexus

# Expose HTTP healthcheck and Prometheus metrics port
EXPOSE 8080

# Built-in Docker healthcheck probe using internal /healthz endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.getenv('HEALTH_SERVER_PORT', '8080'); urllib.request.urlopen(f'http://127.0.0.1:{port}/healthz', timeout=3)"

CMD ["python", "main.py"]
