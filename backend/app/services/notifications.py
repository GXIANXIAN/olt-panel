from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.timeutils import utc_now
from app.models import InAppNotification


def create_notification(
    db: Session,
    *,
    category: str,
    title: str,
    message: str,
    link: str | None = None,
    commit: bool = True,
) -> InAppNotification:
    row = InAppNotification(
        category=category,
        title=title[:160],
        message=message,
        link=link,
        created_at=utc_now(),
    )
    db.add(row)
    if commit:
        db.commit()
        db.refresh(row)
    return row


def list_notifications(db: Session, *, limit: int = 50) -> tuple[list[InAppNotification], int]:
    rows = list(
        db.scalars(
            select(InAppNotification)
            .order_by(InAppNotification.created_at.desc(), InAppNotification.id.desc())
            .limit(max(1, min(limit, 200)))
        ).all()
    )
    unread = int(
        db.scalar(
            select(func.count()).select_from(InAppNotification).where(
                InAppNotification.read_at.is_(None)
            )
        )
        or 0
    )
    return rows, unread


def mark_notification_read(db: Session, notification_id: int, username: str) -> InAppNotification:
    row = db.get(InAppNotification, notification_id)
    if row is None:
        raise ValueError("站内通知不存在")
    if row.read_at is None:
        row.read_at = utc_now()
        row.read_by = username
        db.commit()
        db.refresh(row)
    return row


def mark_all_read(db: Session, username: str) -> int:
    rows = list(
        db.scalars(
            select(InAppNotification).where(InAppNotification.read_at.is_(None))
        ).all()
    )
    now = utc_now()
    for row in rows:
        row.read_at = now
        row.read_by = username
    db.commit()
    return len(rows)
