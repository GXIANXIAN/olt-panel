from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.config import Settings, get_settings
from app.core.timeutils import utc_now
from app.models import Setting
from app.services.backups import create_backup
from app.services.metrics import rollup_metrics
from app.services.reports import generate_daily_report
from app.services.retention import apply_retention
from app.services.settings import get_setting_int, set_setting

logger = logging.getLogger(__name__)


def _local_now(settings: Settings) -> datetime:
    return datetime.now(ZoneInfo(settings.schedule_timezone))


def run_periodic(db) -> dict:
    """Minute-level jobs: aggregate completed raw buckets into 1m/1h."""
    return rollup_metrics(db, now=utc_now())


def run_daily_jobs(db, *, now: datetime | None = None, local_now: datetime | None = None) -> dict:
    """Run backup+retention at configured local hour; daily report at its hour.

    Uses local dates stored in settings so a restart does not duplicate a run
    and a missed run catches up once. Returns what was executed.
    """
    settings = get_settings()
    if local_now is None:
        local_now = _local_now(settings)
    now = now or utc_now()
    today = local_now.strftime("%Y-%m-%d")
    result: dict[str, str] = {}
    backup_hour = get_setting_int(db, "backup_daily_hour", 2)
    report_hour = get_setting_int(db, "report_daily_hour", 8)

    def _last(key: str) -> str:
        row = db.get(Setting, key)
        return row.value if row else ""

    if local_now.hour >= backup_hour and _last("daily_backup_last_date") != today:
        record = create_backup(db, kind="scheduled", actor_username="system")
        retention = apply_retention(db, now=now)
        set_setting(db, "daily_backup_last_date", today)
        result["backup"] = record.status
        result["retention_deleted"] = str(sum(retention.values()))
        if record.status != "ok":
            logger.error("scheduled backup failed: %s", record.error)
    if local_now.hour >= report_hour and _last("daily_report_last_date") != today:
        export = generate_daily_report(db, now=now, actor_username="system")
        set_setting(db, "daily_report_last_date", today)
        result["daily_report"] = export.file_name
        logger.info("daily report generated: %s", export.file_name)
    return result


class SchedulerWorker:
    """Small single-process scheduler for rollups, backups and daily reports."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._task: asyncio.Task | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        if self.running:
            return
        self._task = asyncio.create_task(self.run(), name="panel-scheduler")

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def run(self) -> None:

        logger.info("scheduler loop started (rollup every 60s; backup 02:00; report 08:00 local)")
        next_rollup = asyncio.get_running_loop().time()
        while True:
            loop_time = asyncio.get_running_loop().time()
            try:
                if loop_time >= next_rollup:
                    await asyncio.to_thread(self._tick)
                    next_rollup = loop_time + 60
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("scheduler tick failed")
                next_rollup = loop_time + 60
            await asyncio.sleep(5)

    def _tick(self) -> None:
        from app.core.database import SessionLocal

        with SessionLocal() as db:
            run_periodic(db)
            run_daily_jobs(db, local_now=_local_now(self.settings))
