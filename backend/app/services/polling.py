from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.crypto import decrypt_secret
from app.core.database import SessionLocal
from app.core.timeutils import utc_now
from app.models import Board, Device, Onu, OnuStateEvent, Port
from app.poller.base import DeviceSnapshot
from app.poller.mock import MockSource
from app.poller.snmp_source import SnmpSource
from app.services.alerts import evaluate_alerts
from app.services.metrics import record_poll_metrics

logger = logging.getLogger(__name__)

# Keep the first three attempts at the normal cadence so the planned
# "3 consecutive failures in ~45s" alert rule can still fire. Starting with the
# fourth consecutive failure, space retries out (30s → 60s → 120s cap).
_BACKOFF_AFTER_FAILURES = 3
_BACKOFF_MAX_SECONDS = 120.0


def _next_poll_delay(interval_seconds: int, consecutive_failures: int) -> float:
    """Delay from the start of one poll cycle to the start of the next."""
    interval = float(max(1, int(interval_seconds)))
    if consecutive_failures <= _BACKOFF_AFTER_FAILURES:
        return interval
    cap = max(_BACKOFF_MAX_SECONDS, interval)
    delay = interval * (2 ** (consecutive_failures - _BACKOFF_AFTER_FAILURES))
    return min(delay, cap)


@dataclass(slots=True)
class DeviceConfig:
    id: int
    name: str
    mode: str
    host: str
    snmp_port: int
    community_enc: str | None
    poll_interval: int


def load_enabled_devices() -> list[DeviceConfig]:
    with SessionLocal() as db:
        rows = db.scalars(
            select(Device).where(Device.enabled.is_(True)).order_by(Device.id)
        ).all()
        return [
            DeviceConfig(
                id=row.id,
                name=row.name,
                mode=row.mode,
                host=row.host,
                snmp_port=row.snmp_port,
                community_enc=row.community_ro_enc,
                poll_interval=row.poll_interval,
            )
            for row in rows
        ]


def _apply_snapshot_or_error(
    device_id: int,
    snapshot: DeviceSnapshot | None,
    error: str | None,
    duration_ms: int,
    observed_at: datetime,
) -> None:
    """Persist one poll result. On an error, keep the last good snapshot."""
    with SessionLocal() as db:
        device = db.get(Device, device_id)
        if device is None:
            return
        device.last_poll_at = observed_at
        device.poll_duration_ms = duration_ms
        if error is not None or snapshot is None:
            device.status = "error"
            device.last_error = (error or "poll failed")[:500]
            device.consecutive_failures += 1
            try:
                evaluate_alerts(
                    db,
                    device_id=device_id,
                    snapshot=None,
                    error=error or "poll failed",
                    observed_at=observed_at,
                )
            except Exception:
                logger.exception("alert evaluation failed after poll error")
            db.commit()
            return

        device.status = "ok"
        device.last_success_at = observed_at
        device.last_error = None
        device.consecutive_failures = 0
        device.model = snapshot.model or device.model
        device.firmware = snapshot.firmware or device.firmware
        device.serial = snapshot.serial or device.serial
        device.sys_descr = snapshot.sys_descr or device.sys_descr
        device.sys_object_id = snapshot.sys_object_id or device.sys_object_id
        device.location = snapshot.location or device.location
        if snapshot.uptime_seconds is not None:
            device.uptime_seconds = snapshot.uptime_seconds
        if snapshot.cpu_percent is not None:
            device.cpu_percent = snapshot.cpu_percent
        if snapshot.memory_percent is not None:
            device.memory_percent = snapshot.memory_percent
        if snapshot.temperature_c is not None:
            device.temperature_c = snapshot.temperature_c
        device.frame_power_w = snapshot.frame_power_w

        # ---- Boards -----------------------------------------------------
        existing_boards = {
            row.slot: row
            for row in db.scalars(select(Board).where(Board.device_id == device_id)).all()
        }
        seen_slots: set[int] = set()
        for item in snapshot.boards:
            row = existing_boards.get(item.slot)
            if row is None:
                row = Board(device_id=device_id, slot=item.slot)
                db.add(row)
            row.board_type = item.board_type
            row.board_desc = item.board_desc
            row.work_mode = item.work_mode
            row.status = item.status
            row.software_version = item.software_version
            row.serial = item.serial
            row.temperature_c = item.temperature_c
            row.cpu_percent = item.cpu_percent
            row.memory_percent = item.memory_percent
            row.power_w = item.power_w
            row.updated_at = observed_at
            seen_slots.add(item.slot)
        for slot, row in existing_boards.items():
            if slot not in seen_slots:
                db.delete(row)

        # ---- Ports ------------------------------------------------------
        existing_ports = {
            (row.board_slot, row.port_no, row.port_type): row
            for row in db.scalars(select(Port).where(Port.device_id == device_id)).all()
        }
        onu_counts: dict[tuple[int, int], tuple[int, int]] = {}
        for onu in snapshot.onus:
            total, online = onu_counts.get((onu.board_slot, onu.port_no), (0, 0))
            onu_counts[(onu.board_slot, onu.port_no)] = (
                total + 1,
                online + (1 if onu.online_state == "online" else 0),
            )
        seen_ports: set[tuple[int, int, str]] = set()
        for item in snapshot.ports:
            key = (item.board_slot, item.port_no, item.port_type)
            row = existing_ports.get(key)
            if row is None:
                row = Port(
                    device_id=device_id,
                    board_slot=item.board_slot,
                    port_no=item.port_no,
                    port_type=item.port_type,
                )
                db.add(row)
            total, online = onu_counts.get((item.board_slot, item.port_no), (0, 0))
            row.name = item.name
            row.admin_status = item.admin_status
            row.oper_status = item.oper_status
            row.onu_total_count = total
            row.onu_online_count = online
            row.tx_power_dbm = item.tx_power_dbm
            row.updated_at = observed_at
            seen_ports.add(key)
        for key, row in existing_ports.items():
            if key not in seen_ports:
                db.delete(row)

        # ---- ONUs -------------------------------------------------------
        existing_onus = {
            (row.board_slot, row.port_no, row.onu_id): row
            for row in db.scalars(select(Onu).where(Onu.device_id == device_id)).all()
        }
        snapshot_keys = {(o.board_slot, o.port_no, o.onu_id) for o in snapshot.onus}
        for key, row in existing_onus.items():
            if key not in snapshot_keys:
                db.delete(row)
        db.flush()

        for item in snapshot.onus:
            key = (item.board_slot, item.port_no, item.onu_id)
            row = existing_onus.get(key)
            previous_state: str | None = None
            if row is None:
                row = Onu(
                    device_id=device_id,
                    board_slot=item.board_slot,
                    port_no=item.port_no,
                    onu_id=item.onu_id,
                    sn=item.sn,
                    online_state="unknown",
                )
                db.add(row)
            else:
                previous_state = row.online_state
            row.sn = item.sn
            if item.if_index is not None:
                row.if_index = item.if_index
            row.model = item.model
            row.description = item.description
            row.online_state = item.online_state
            row.distance_m = item.distance_m
            row.rx_dbm = item.rx_dbm
            row.tx_dbm = item.tx_dbm
            row.olt_rx_dbm = item.olt_rx_dbm
            if item.online_state == "online":
                row.last_seen_at = observed_at
            elif previous_state is None and row.last_seen_at is None:
                row.last_seen_at = item.last_seen_at or item.last_up_at
            # For an existing offline ONU, keep the last time it was observed
            # online (the previous poll) instead of copying a shifting fixture
            # value or an older OLT timestamp over it.
            state_changed = previous_state is not None and previous_state != item.online_state
            if previous_state is None or state_changed:
                row.last_state_change_at = item.last_state_change_at or observed_at
            row.updated_at = observed_at
            db.flush()

            if previous_state != item.online_state:
                db.add(
                    OnuStateEvent(
                        onu_id=row.id,
                        from_state=previous_state or "unknown",
                        to_state=item.online_state,
                        changed_at=item.last_state_change_at or observed_at,
                        source="poll",
                    )
                )
        record_poll_metrics(
            db,
            device_id=device_id,
            snapshot=snapshot,
            observed_at=observed_at,
        )
        try:
            evaluate_alerts(
                db,
                device_id=device_id,
                snapshot=snapshot,
                error=None,
                observed_at=observed_at,
            )
        except Exception:
            logger.exception("alert evaluation failed after poll success")
        db.commit()


class PollerWorker:
    """Single-worker background poller with a non-overlapping loop."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        devices_loader=load_enabled_devices,
    ) -> None:
        self.settings = settings or get_settings()
        self._devices_loader = devices_loader
        self._loop_task: asyncio.Task | None = None
        self._running = asyncio.Lock()
        self._wake = asyncio.Event()

    @property
    def running(self) -> bool:
        return self._loop_task is not None and not self._loop_task.done()

    async def start(self) -> None:
        if self._loop_task is not None and not self._loop_task.done():
            return
        self._loop_task = asyncio.create_task(self.run(), name="olt-poller")

    async def stop(self) -> None:
        task = self._loop_task
        self._loop_task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    def request_poll_now(self) -> None:
        """Wake the loop early, e.g. after the polling target was changed."""
        self._wake.set()

    async def run(self) -> None:
        interval = max(1, int(self.settings.poll_interval_seconds))
        logger.info("poller loop started (interval=%ss, start-to-start)", interval)
        consecutive_failures = 0
        while True:
            self._wake.clear()
            started = time.monotonic()
            try:
                succeeded = await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("poller iteration failed")
                succeeded = False

            if succeeded:
                if consecutive_failures:
                    logger.info(
                        "poller recovered after %d consecutive failure(s)",
                        consecutive_failures,
                    )
                consecutive_failures = 0
            else:
                consecutive_failures += 1

            delay = _next_poll_delay(interval, consecutive_failures)
            if delay > interval:
                logger.warning(
                    "poller backoff: %d consecutive failure(s), next attempt in %.0fs",
                    consecutive_failures,
                    delay,
                )

            # Schedule from the start of this cycle so the configured interval
            # is the real start-to-start period (the SNMP poll takes ~1.5-1.9s).
            remaining = started + delay - time.monotonic()
            if remaining > 0:
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=remaining)
                except TimeoutError:
                    pass

    async def poll_once(self) -> bool:
        devices = await asyncio.to_thread(self._devices_loader)
        succeeded = True
        for config in devices:
            succeeded = (await self.poll_device(config)) and succeeded
        return succeeded

    async def poll_device(self, config: DeviceConfig) -> bool:
        if self._running.locked():
            logger.debug("poll already running; skipping device %s", config.id)
            return True
        async with self._running:
            started = time.monotonic()
            observed_at = utc_now()
            snapshot: DeviceSnapshot | None = None
            error: str | None = None
            try:
                if config.mode == "mock":
                    snapshot = MockSource().collect(observed_at)
                elif config.mode == "snmp":
                    community = decrypt_secret(config.community_enc)
                    if not community:
                        raise RuntimeError("SNMP community is not configured")
                    source = SnmpSource(
                        config.host,
                        config.snmp_port,
                        community,
                        timeout=self.settings.snmp_timeout_seconds,
                        retries=self.settings.snmp_retries,
                    )
                    snapshot = await source.collect()
                else:
                    raise RuntimeError(f"unsupported device mode: {config.mode}")
            except Exception as exc:  # noqa: BLE001 - poll errors must not kill the loop
                error = f"{type(exc).__name__}: {exc}"
                logger.warning("poll failed for device %s: %s", config.id, error)
            duration_ms = int((time.monotonic() - started) * 1000)
            await asyncio.to_thread(
                _apply_snapshot_or_error,
                config.id,
                snapshot,
                error,
                duration_ms,
                observed_at,
            )
            if error is None:
                logger.info(
                    "polled %s in %dms (boards=%d ports=%d onus=%d)",
                    config.name,
                    duration_ms,
                    len(snapshot.boards) if snapshot else 0,
                    len(snapshot.ports) if snapshot else 0,
                    len(snapshot.onus) if snapshot else 0,
                )
            return error is None
