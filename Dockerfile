# Override BASE_REGISTRY if you use a Docker registry mirror, e.g.
#   docker compose build --build-arg BASE_REGISTRY=mirror.example.com/library
ARG BASE_REGISTRY=docker.io/library

# ---------- frontend build (Node / Vite 8 / pnpm) ----------
FROM ${BASE_REGISTRY}/node:24-bookworm-slim AS frontend-build

WORKDIR /build/frontend
ENV CI=true
RUN npm install -g pnpm@11.28.5 \
    && pnpm --version

# The pnpm lockfile is generated with the hoisted linker; this is required by
# Vite 8 / Rolldown so Vue's internal @vue/* imports resolve the same way.
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/.npmrc ./
RUN pnpm install --frozen-lockfile --ignore-scripts

COPY frontend/ ./
RUN pnpm --config.verifyDepsBeforeRun=false build

# ---------- runtime (Python 3.12) ----------
FROM ${BASE_REGISTRY}/python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PANEL_DATA_DIR=/app/data \
    HOME=/app/data \
    TZ=Asia/Shanghai

WORKDIR /app/backend

COPY backend/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock

COPY backend/ ./
RUN sed -i 's/\r$//' docker-entrypoint.sh && chmod 755 docker-entrypoint.sh

COPY --from=frontend-build /build/frontend/dist /app/frontend/dist

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"]

ENTRYPOINT ["/app/backend/docker-entrypoint.sh"]
