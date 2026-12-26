from __future__ import annotations

import asyncio
from datetime import datetime

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.timeutils import utc_now
from app.models import Board, Device, Onu
from app.poller.mock import MockSource
from app.poller.snmp_source import (
    SnmpSource,
    _parse_date_and_time,
    _short_board_version,
)
from app.services.polling import (
    PollerWorker,
    _apply_snapshot_or_error,
    _next_poll_delay,
)


def test_mock_poll_updates_database_and_keeps_stable_ids():
    with SessionLocal() as db:
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        assert device is not None
        onu_ids_before = sorted(row.id for row in db.scalars(select(Onu)).all())
    worker = PollerWorker()

    async def run_poll():
        devices = await asyncio.to_thread(worker._devices_loader)
        assert len(devices) == 1
        assert await worker.poll_device(devices[0]) is True

    asyncio.run(run_poll())
    with SessionLocal() as db:
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        assert device is not None
        assert device.status == "ok"
        assert device.last_success_at is not None
        assert device.last_error is None
        assert device.consecutive_failures == 0
        assert device.model == "MA5608T"
        onu_ids_after = sorted(row.id for row in db.scalars(select(Onu)).all())
        assert onu_ids_after == onu_ids_before


def test_snmp_parser_helpers():
    parse = SnmpSource._parse_pon_name
    assert parse("GPON 0/1/5") == (0, 1, 5)
    assert parse("GPON 0/1/5 ") == (0, 1, 5)
    assert parse("ethernet0/2/0") is None
    assert parse("EPON 0/2/3") == (0, 2, 3)

    assert _short_board_version("Software Version: MA5600V800R018C00\r\n") == "MA5600V800R018C00"
    assert _short_board_version("APP Version: 687(2022-4-6)") == "APP 687(2022-4-6)"
    assert _short_board_version("") is None

    raw = bytes([0x07, 0xE9, 12, 25, 1, 20, 30, 0, 1, 8, 0])
    parsed = _parse_date_and_time(raw)
    assert parsed is not None
    assert parsed.year == 2025
    assert parsed.month == 12 and parsed.day == 24
    assert parsed.hour == 17 and parsed.minute == 20  # local +08:00 -> UTC

    # Real MA5608T firmware: '+'/'-' as ASCII bytes, then binary hours/minutes.
    huawei_plus = bytes([0x07, 0xEA, 12, 25, 2, 50, 16, 0, 0x2B, 8, 0])
    parsed_plus = _parse_date_and_time(huawei_plus)
    assert parsed_plus == datetime(2026, 12, 24, 18, 50, 16)
    huawei_minus = bytes([0x07, 0xEA, 12, 24, 20, 0, 0, 0, 0x2D, 5, 30])
    parsed_minus = _parse_date_and_time(huawei_minus)
    assert parsed_minus == datetime(2026, 12, 25, 1, 30, 0)

    assert _parse_date_and_time(bytes(11)) is None
    assert _parse_date_and_time(None) is None


def test_poll_error_preserves_last_snapshot_and_recovers():
    with SessionLocal() as db:
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        assert device is not None
        device_id = device.id
        success_before = device.last_success_at
        boards_before = db.scalar(
            select(func.count()).select_from(Board).where(Board.device_id == device_id)
        )
    assert boards_before == 6

    error_now = utc_now()
    _apply_snapshot_or_error(device_id, None, "SnmpPollError: timeout", 500, error_now)
    with SessionLocal() as db:
        device = db.get(Device, device_id)
        assert device is not None
        assert device.status == "error"
        assert device.last_error == "SnmpPollError: timeout"
        assert device.consecutive_failures == 1
        assert device.last_poll_at == error_now
        assert device.last_success_at == success_before
        assert (
            db.scalar(select(func.count()).select_from(Board).where(Board.device_id == device_id))
            == 6
        )

    snapshot = MockSource().collect(utc_now())
    _apply_snapshot_or_error(device_id, snapshot, None, 42, utc_now())
    with SessionLocal() as db:
        device = db.get(Device, device_id)
        assert device is not None
        assert device.status == "ok"
        assert device.last_error is None
        assert device.consecutive_failures == 0
        assert device.last_success_at is not None


def test_poll_schedule_keeps_interval_then_backs_off():
    # Start-to-start scheduling: normal interval, with the first three
    # consecutive failures still at base cadence so 3-in-45s alerting works.
    assert _next_poll_delay(15, 0) == 15.0
    assert _next_poll_delay(15, 1) == 15.0
    assert _next_poll_delay(15, 3) == 15.0
    assert _next_poll_delay(15, 4) == 30.0
    assert _next_poll_delay(15, 5) == 60.0
    assert _next_poll_delay(15, 6) == 120.0
    assert _next_poll_delay(15, 10) == 120.0  # capped
    assert _next_poll_delay(60, 4) == 120.0
