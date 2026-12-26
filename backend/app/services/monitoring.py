from __future__ import annotations

from datetime import datetime

from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.timeutils import utc_now
from app.models import Board, Device, Onu, OnuStateEvent, Port
from app.schemas.monitoring import (
    BoardListOut,
    BoardOut,
    DeviceOut,
    FreshnessMeta,
    OnuDetailOut,
    OnuEventOut,
    OnuListOut,
    OnuOut,
    OverviewOut,
    OverviewSummary,
    PortListOut,
    PortOut,
)

SLOT_COUNT = 6


def get_device(db: Session) -> Device | None:
    return db.scalar(select(Device).order_by(Device.id).limit(1))


def _stale_after_seconds(device: Device) -> float:
    settings = get_settings()
    return max(float(device.poll_interval) * settings.stale_cycles, 30.0)


def _data_stale(device: Device, now: datetime | None = None) -> bool:
    if device.last_success_at is None:
        return True
    now = now or utc_now()
    return (now - device.last_success_at).total_seconds() > _stale_after_seconds(device)


def freshness_meta(device: Device) -> FreshnessMeta:
    return FreshnessMeta(
        last_poll_at=device.last_poll_at,
        last_success_at=device.last_success_at,
        data_stale=_data_stale(device),
        stale_after_seconds=_stale_after_seconds(device),
        poll_interval_seconds=device.poll_interval,
        device_status=device.status,
        poll_duration_ms=device.poll_duration_ms,
        last_error=device.last_error,
    )


def device_out(device: Device) -> DeviceOut:
    return DeviceOut(
        id=device.id,
        name=device.name,
        host=device.host,
        snmp_port=device.snmp_port,
        community_configured=bool(device.community_ro_enc),
        mode=device.mode,
        model=device.model,
        firmware=device.firmware,
        serial=device.serial,
        sys_descr=device.sys_descr,
        sys_object_id=device.sys_object_id,
        location=device.location,
        uptime_seconds=device.uptime_seconds,
        cpu_percent=device.cpu_percent,
        memory_percent=device.memory_percent,
        temperature_c=device.temperature_c,
        frame_power_w=device.frame_power_w,
        status=device.status,
        poll_interval_seconds=device.poll_interval,
        last_poll_at=device.last_poll_at,
        last_success_at=device.last_success_at,
        last_error=device.last_error,
        poll_duration_ms=device.poll_duration_ms,
        data_stale=_data_stale(device),
        stale_after_seconds=_stale_after_seconds(device),
    )


def _boards(db: Session, device_id: int) -> list[BoardOut]:
    rows = db.scalars(
        select(Board).where(Board.device_id == device_id).order_by(Board.slot)
    ).all()
    return [BoardOut.model_validate(row) for row in rows]


def _ports(db: Session, device_id: int) -> list[PortOut]:
    rows = db.scalars(
        select(Port)
        .where(Port.device_id == device_id)
        .order_by(Port.board_slot, Port.port_no)
    ).all()
    return [PortOut.model_validate(row) for row in rows]


def _onus(db: Session, device_id: int) -> list[Onu]:
    return list(
        db.scalars(
            select(Onu)
            .where(Onu.device_id == device_id)
            .order_by(Onu.board_slot, Onu.port_no, Onu.onu_id)
        ).all()
    )


def build_overview(db: Session) -> OverviewOut | None:
    device = get_device(db)
    if device is None:
        return None
    boards = _boards(db, device.id)
    ports = _ports(db, device.id)
    onus = _onus(db, device.id)
    online = sum(1 for onu in onus if onu.online_state == "online")
    offline = sum(1 for onu in onus if onu.online_state == "offline")
    unknown = len(onus) - online - offline
    summary = OverviewSummary(
        slots_total=max(SLOT_COUNT, max((b.slot for b in boards), default=-1) + 1),
        boards_present=sum(1 for board in boards if board.board_type),
        boards_normal=sum(1 for board in boards if board.status == "normal"),
        boards_abnormal=sum(
            1 for board in boards if board.board_type and board.status != "normal"
        ),
        pon_total=len(ports),
        pon_up=sum(1 for port in ports if port.oper_status == "up"),
        onu_total=len(onus),
        onu_online=online,
        onu_offline=offline,
        onu_unknown=unknown,
    )
    offline_rows = sorted(
        (onu for onu in onus if onu.online_state != "online"),
        key=lambda onu: (
            onu.last_state_change_at is not None,
            onu.last_state_change_at or datetime.min,
        ),
        reverse=True,
    )[:5]
    return OverviewOut(
        device=device_out(device),
        summary=summary,
        boards=boards,
        ports=ports,
        offline_onus=[OnuOut.model_validate(row) for row in offline_rows],
    )


def build_boards(db: Session) -> BoardListOut | None:
    device = get_device(db)
    if device is None:
        return None
    return BoardListOut(items=_boards(db, device.id), meta=freshness_meta(device))


def build_ports(db: Session, board_slot: int | None = None) -> PortListOut | None:
    device = get_device(db)
    if device is None:
        return None
    ports = _ports(db, device.id)
    if board_slot is not None:
        ports = [port for port in ports if port.board_slot == board_slot]
    return PortListOut(items=ports, meta=freshness_meta(device))


def build_onu_list(
    db: Session,
    *,
    board_slot: int | None = None,
    port_no: int | None = None,
    online_state: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
    sort: str = "slot",
    order: str = "asc",
) -> OnuListOut | None:
    device = get_device(db)
    if device is None:
        return None
    stmt = select(Onu).where(Onu.device_id == device.id)
    if board_slot is not None:
        stmt = stmt.where(Onu.board_slot == board_slot)
    if port_no is not None:
        stmt = stmt.where(Onu.port_no == port_no)
    if online_state is not None:
        stmt = stmt.where(Onu.online_state == online_state)
    text = (q or "").strip()
    if text:
        like = f"%{text}%"
        conditions = [
            Onu.sn.ilike(like),
            Onu.description.ilike(like),
            Onu.model.ilike(like),
        ]
        if text.isdigit():
            conditions.append(Onu.onu_id == int(text))
        stmt = stmt.where(or_(*conditions))

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    sort_columns = {
        "slot": Onu.board_slot,
        "port": Onu.port_no,
        "onu_id": Onu.onu_id,
        "sn": Onu.sn,
        "description": Onu.description,
        "state": Onu.online_state,
        "last_seen": Onu.last_seen_at,
        "rx": Onu.rx_dbm,
    }
    column = sort_columns.get(sort, Onu.board_slot)
    direction = desc if order.lower() == "desc" else asc
    stmt = stmt.order_by(direction(column), asc(Onu.board_slot), asc(Onu.port_no), asc(Onu.onu_id))
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return OnuListOut(
        items=[OnuOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        meta=freshness_meta(device),
    )


def build_onu_detail(db: Session, onu_id: int) -> OnuDetailOut | None:
    device = get_device(db)
    if device is None:
        return None
    row = db.scalar(select(Onu).where(Onu.id == onu_id, Onu.device_id == device.id))
    if row is None:
        return None
    events = db.scalars(
        select(OnuStateEvent)
        .where(OnuStateEvent.onu_id == row.id)
        .order_by(desc(OnuStateEvent.changed_at), desc(OnuStateEvent.id))
        .limit(20)
    ).all()
    detail = OnuDetailOut.model_validate(row)
    detail.events = [OnuEventOut.model_validate(event) for event in events]
    return detail
