from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

from app.api.deps import DbDep
from app.core.config import get_settings
from app.schemas.monitoring import HealthOut

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthOut)
def health(request: Request, db: DbDep) -> HealthOut:
    db.execute(text("SELECT 1"))
    poller = getattr(request.app.state, "poller", None)
    return HealthOut(
        version=get_settings().app_version,
        poller_running=bool(poller is not None and poller.running),
    )
