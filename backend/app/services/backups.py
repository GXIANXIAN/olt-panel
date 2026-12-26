from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.timeutils import utc_now
from app.models import BackupRecord
from app.services.auth import record_audit
from app.services.notifications import create_notification
from app.services.settings import get_setting_int

logger = logging.getLogger(__name__)


class BackupError(RuntimeError):
    pass


def _db_path() -> Path:
    settings = get_settings()
    return settings.resolved_data_dir / "olt_panel.db"


def create_backup(
    db: Session,
    *,
    kind: str = "scheduled",
    actor_id: int | None = None,
    actor_username: str | None = None,
    client_ip: str | None = None,
) -> BackupRecord:
    settings = get_settings()
    settings.ensure_directories()
    backup_dir = settings.resolved_data_dir / "backups"
    now = utc_now()
    # File names use the operator's local timezone (record timestamps stay UTC).
    local_now = now.replace(tzinfo=UTC).astimezone(ZoneInfo(settings.schedule_timezone))
    stamp = local_now.strftime("%Y%m%d-%H%M%S")
    file_name = f"olt-panel-{stamp}.db"
    dest = backup_dir / file_name
    # Never escape the backups directory even after a future config change.
    dest = dest.resolve()
    if backup_dir.resolve() not in dest.parents:
        raise BackupError("备份路径无效")
    record = BackupRecord(
        file_name=file_name,
        file_size=0,
        kind=kind,
        status="failed",
        created_at=now,
    )
    try:
        source = sqlite3.connect(f"file:{_db_path()}?mode=ro", uri=True)
        target = sqlite3.connect(dest)
        try:
            source.backup(target)
            target.commit()
            integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            target.close()
            source.close()
        if integrity != "ok":
            raise BackupError(f"备份完整性检查失败：{integrity}")
        record.file_size = dest.stat().st_size
        record.status = "ok"
        db.add(record)
        record_audit(
            db,
            action="backup.create",
            result="ok",
            client_ip=client_ip,
            user_id=actor_id,
            username=actor_username or "system",
            target=file_name,
            params_sanitized=f'{{"kind":"{kind}","bytes":{record.file_size}}}',
        )
        db.commit()
        db.refresh(record)
        prune_backups(db)
        logger.info("sqlite backup ok: %s (%s bytes)", dest, record.file_size)
        return record
    except Exception as exc:  # noqa: BLE001 - backup failures must be reported, not crash caller
        record.error = str(exc)[:500]
        db.add(record)
        record_audit(
            db,
            action="backup.create",
            result="failed",
            client_ip=client_ip,
            user_id=actor_id,
            username=actor_username or "system",
            target=file_name,
            params_sanitized=f'{{"kind":"{kind}","error":"{str(exc)[:200]}"}}',
        )
        try:
            create_notification(
                db,
                category="backup",
                title="自动备份失败",
                message=f"SQLite 备份失败：{str(exc)[:300]}",
                link="/reports",
                commit=False,
            )
        except Exception:
            logger.exception("failed to create backup failure notification")
        db.commit()
        logger.exception("sqlite backup failed")
        return record


def list_backups(db: Session, *, limit: int = 30) -> list[BackupRecord]:
    return list(
        db.scalars(
            select(BackupRecord)
            .order_by(BackupRecord.created_at.desc(), BackupRecord.id.desc())
            .limit(limit)
        ).all()
    )


def prune_backups(db: Session, *, now: datetime | None = None) -> int:
    now = now or utc_now()
    days = max(1, get_setting_int(db, "retention_backup_days", 14))
    cutoff = now - timedelta(days=days)
    rows = list(
        db.scalars(select(BackupRecord).where(BackupRecord.created_at < cutoff)).all()
    )
    backup_dir = (get_settings().resolved_data_dir / "backups").resolve()
    for row in rows:
        path = (backup_dir / row.file_name).resolve()
        if backup_dir in path.parents and path.is_file():
            path.unlink(missing_ok=True)
        db.delete(row)
    if rows:
        db.commit()
    return len(rows)


def delete_backup_records(db: Session, ids: list[int]) -> int:  # pragma: no cover - admin cleanup helper
    if not ids:
        return 0
    return db.execute(delete(BackupRecord).where(BackupRecord.id.in_(ids))).rowcount or 0
