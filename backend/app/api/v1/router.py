from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    alerts,
    audit,
    auth,
    backups,
    monitoring,
    notifications,
    onu_writes,
    reports,
    system,
    trends,
    users,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(system.router)
api_router.include_router(auth.router)
api_router.include_router(monitoring.router)
api_router.include_router(trends.router)
api_router.include_router(alerts.router)
api_router.include_router(notifications.router)
api_router.include_router(users.router)
api_router.include_router(audit.router)
api_router.include_router(reports.router)
api_router.include_router(backups.router)
api_router.include_router(onu_writes.router)
