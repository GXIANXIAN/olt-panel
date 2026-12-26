from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Setting

DEFAULT_SETTINGS: dict[str, str] = {
    "retention_raw_days": "7",
    "retention_raw_onu_days": "14",
    "retention_1m_days": "30",
    "retention_1h_days": "365",
    "retention_event_days": "365",
    "retention_alert_days": "365",
    "retention_notification_days": "90",
    "retention_audit_days": "180",
    "retention_export_days": "30",
    "retention_backup_days": "14",
    "alerts_bootstrap_done": "0",
    "backup_daily_hour": "2",
    "report_daily_hour": "8",
    "onu_writes_paused": "0",
}


def seed_settings(db: Session) -> None:
    existing = {row.key for row in db.query(Setting).all()}
    for key, value in DEFAULT_SETTINGS.items():
        if key not in existing:
            db.add(Setting(key=key, value=value))
    db.commit()


def get_setting(db: Session, key: str, default: str | None = None) -> str | None:
    row = db.get(Setting, key)
    if row is None:
        return DEFAULT_SETTINGS.get(key, default)
    return row.value


def get_setting_int(db: Session, key: str, default: int = 0) -> int:
    value = get_setting(db, key)
    try:
        return int(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def set_setting(db: Session, key: str, value: str, *, commit: bool = True) -> Setting:
    row = db.get(Setting, key)
    if row is None:
        row = Setting(key=key, value=value)
        db.add(row)
    else:
        row.value = value
    if commit:
        db.commit()
    return row
