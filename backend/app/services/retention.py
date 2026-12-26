from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.timeutils import utc_now
from app.models import (
    Alert,
    AuditLog,
    BackupRecord,
    InAppNotification,
    NotificationLog,
    OnuStateEvent,
    ReportExport,
)
from app.services.metrics import cleanup_metrics
from app.services.settings import get_setting_int


def _cutoff(now: datetime, days: int) -> datetime:
    return now - timedelta(days=max(1, days))


def apply_retention(db: Session, *, now: datetime | None = None) -> dict[str, int]:
    """Delete rows/files beyond configured retention. Never deletes open alerts."""
    now = now or utc_now()
    counts: dict[str, int] = {}
    counts["metric_points"] = cleanup_metrics(db, now=now)
    counts["onu_state_events"] = (
        db.execute(
            delete(OnuStateEvent).where(
                OnuStateEvent.changed_at
                < _cutoff(now, get_setting_int(db, "retention_event_days", 365))
            )
        ).rowcount
        or 0
    )
    counts["alerts"] = (
        db.execute(
            delete(Alert).where(
                Alert.status == "resolved",
                Alert.last_seen_at
                < _cutoff(now, get_setting_int(db, "retention_alert_days", 365)),
            )
        ).rowcount
        or 0
    )
    note_cutoff = _cutoff(now, get_setting_int(db, "retention_notification_days", 90))
    counts["notification_logs"] = (
        db.execute(
            delete(NotificationLog).where(NotificationLog.created_at < note_cutoff)
        ).rowcount
        or 0
    )
    counts["in_app_notifications"] = (
        db.execute(
            delete(InAppNotification).where(InAppNotification.created_at < note_cutoff)
        ).rowcount
        or 0
    )
    counts["audit_logs"] = (
        db.execute(
            delete(AuditLog).where(
                AuditLog.ts < _cutoff(now, get_setting_int(db, "retention_audit_days", 180))
            )
        ).rowcount
        or 0
    )
    export_cutoff = _cutoff(now, get_setting_int(db, "retention_export_days", 30))
    exports = list(
        db.scalars(select(ReportExport).where(ReportExport.created_at < export_cutoff)).all()
    )
    exports_dir = (get_settings().resolved_data_dir / "exports").resolve()
    for row in exports:
        path = (exports_dir / row.file_name).resolve()
        if exports_dir in path.parents and path.is_file():
            path.unlink(missing_ok=True)
        db.delete(row)
    counts["report_exports"] = len(exports)
    backup_cutoff = _cutoff(now, get_setting_int(db, "retention_backup_days", 14))
    backups = list(
        db.scalars(select(BackupRecord).where(BackupRecord.created_at < backup_cutoff)).all()
    )
    backups_dir = (get_settings().resolved_data_dir / "backups").resolve()
    for row in backups:
        path = (backups_dir / row.file_name).resolve()
        if backups_dir in path.parents and path.is_file():
            path.unlink(missing_ok=True)
        db.delete(row)
    counts["backup_records"] = len(backups)
    db.commit()
    return counts
