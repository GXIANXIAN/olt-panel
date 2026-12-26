#!/bin/sh
set -eu

cd /app/backend

# Schema migrations are idempotent; run them before starting the single app
# instance. The data directory is the only writable application path.
alembic upgrade head

exec python -m uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --workers 1 \
    --no-server-header
