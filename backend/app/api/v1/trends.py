from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import CurrentAuth, DbDep
from app.schemas.trends import TrendsOut
from app.services import trends as svc

router = APIRouter(prefix="/trends", tags=["trends"])


@router.get("", response_model=TrendsOut)
def trends(
    db: DbDep,
    _auth: CurrentAuth,
    range_key: Annotated[str, Query(alias="range")] = "24h",
    start: str | None = None,
    end: str | None = None,
) -> TrendsOut:
    try:
        begin, finish, resolution, key = svc.resolve_window(range_key, start, end)
        payload = svc.build_trends(
            db,
            start=begin,
            end=finish,
            resolution=resolution,
            range_key=key,
        )
    except svc.TrendError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return TrendsOut.model_validate(payload)
