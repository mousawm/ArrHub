# syntax=docker/dockerfile:1.7
# ---------- Stage 1: build the frontend ----------
# The built files are the same on every CPU, so build them once on the builder's own
# platform (multi-arch release builds would otherwise run npm under emulation).
FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- Stage 2: python dependencies ----------
FROM python:3.13-slim AS pydeps
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY backend/requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/venv && /opt/venv/bin/pip install -r /tmp/requirements.txt

# ---------- Stage 3: runtime ----------
FROM python:3.13-slim
# Release images get the version from the tag (CI); source builds report "dev".
ARG ARRHUB_VERSION=dev
LABEL org.opencontainers.image.title="ArrHub" \
      org.opencontainers.image.description="Self-hosted control center for the *arr media stack and Proxmox" \
      org.opencontainers.image.version="${ARRHUB_VERSION}"

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Amman \
    PUID=1000 \
    PGID=1000 \
    ARRHUB_CONFIG_DIR=/config \
    ARRHUB_STATIC_DIR=/app/static \
    ARRHUB_PORT=8765 \
    ARRHUB_VERSION=${ARRHUB_VERSION}

# python:slim already ships tzdata + ca-certificates; setpriv/usermod come from the base image.
RUN groupadd -g 1000 arrhub && useradd -u 1000 -g arrhub -d /app -s /usr/sbin/nologin arrhub \
 && mkdir -p /config && chown arrhub:arrhub /config

COPY --from=pydeps /opt/venv /opt/venv
WORKDIR /app
COPY backend/app /app/app
COPY --from=frontend /src/dist /app/static
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod 0755 /entrypoint.sh

VOLUME ["/config"]
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"ARRHUB_PORT\",\"8765\")}/api/health', timeout=4).status==200 else 1)"

ENTRYPOINT ["/entrypoint.sh"]
