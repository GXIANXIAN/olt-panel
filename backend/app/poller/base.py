from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(slots=True)
class BoardData:
    slot: int
    board_type: str | None = None
    board_desc: str | None = None
    work_mode: str | None = None
    status: str = "unknown"
    software_version: str | None = None
    serial: str | None = None
    temperature_c: float | None = None
    cpu_percent: float | None = None
    memory_percent: float | None = None
    power_w: float | None = None


@dataclass(slots=True)
class PortData:
    board_slot: int
    port_no: int
    name: str
    port_type: str = "pon"
    admin_status: str = "up"
    oper_status: str = "up"
    tx_power_dbm: float | None = None


@dataclass(slots=True)
class OnuData:
    board_slot: int
    port_no: int
    onu_id: int
    sn: str
    if_index: int | None = None
    online_state: str = "unknown"
    model: str | None = None
    description: str | None = None
    last_state_change_at: datetime | None = None
    last_up_at: datetime | None = None
    last_down_at: datetime | None = None
    last_seen_at: datetime | None = None
    distance_m: int | None = None
    rx_dbm: float | None = None
    tx_dbm: float | None = None
    olt_rx_dbm: float | None = None


@dataclass(slots=True)
class DeviceSnapshot:
    model: str | None = None
    firmware: str | None = None
    serial: str | None = None
    sys_descr: str | None = None
    sys_object_id: str | None = None
    location: str | None = None
    uptime_seconds: int | None = None
    cpu_percent: float | None = None
    memory_percent: float | None = None
    temperature_c: float | None = None
    frame_power_w: float | None = None
    boards: list[BoardData] = field(default_factory=list)
    ports: list[PortData] = field(default_factory=list)
    onus: list[OnuData] = field(default_factory=list)
