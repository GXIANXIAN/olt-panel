from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import CsrfAuth, CurrentAuth, DbDep
from app.schemas.alerts import NotificationListOut, NotificationOut, OkOut
from app.services import notifications as svc

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationListOut)
def list_notifications(
    db: DbDep,
    _auth: CurrentAuth,
    limit: int = Query(default=50, ge=1, le=200),
) -> NotificationListOut:
    rows, unread = svc.list_notifications(db, limit=limit)
    return NotificationListOut(
        items=[NotificationOut.model_validate(row, from_attributes=True) for row in rows],
        unread=unread,
    )


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: int, db: DbDep, auth: CsrfAuth) -> NotificationOut:
    try:
        row = svc.mark_notification_read(db, notification_id, auth.user.username)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return NotificationOut.model_validate(row, from_attributes=True)


@router.post("/read-all", response_model=OkOut)
def mark_all_read(db: DbDep, auth: CsrfAuth) -> OkOut:
    svc.mark_all_read(db, auth.user.username)
    return OkOut()
