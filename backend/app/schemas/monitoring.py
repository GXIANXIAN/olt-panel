from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

from app.core.timeutils import to_utc_z

UtcDateTime = Annotated[
    datetime,
    PlainSerializer(to_utc_z, return_type=str | None, when_used="json"),
]


class DeviceOut(BaseModel):
    id: int
    name: str
    host: str
    snmp_port: int
    community_configured: bool
    mode: str
    model: str | None
    firmware: str | None
    serial: str | None
    sys_descr: str | None
    sys_object_id: str | None
    location: str | None
    uptime_seconds: int | None
    cpu_percent: float | None
    memory_percent: float | None
    temperature_c: float | None
    frame_power_w: float | None
    status: str
    poll_interval_seconds: int
    last_poll_at: UtcDateTime | None
    last_success_at: UtcDateTime | None
    last_error: str | None
    poll_duration_ms: int | None
    data_stale: bool
    stale_after_seconds: float


class DeviceUpdateRequest(BaseModel):
    """Editable panel-side OLT polling target. The OLT itself is never written."""

    name: str = Field(min_length=1, max_length=100)
    host: str = Field(min_length=1, max_length=255)
    snmp_port: int = Field(ge=1, le=65535)
    community_ro: str | None = Field(default=None, min_length=8, max_length=128)
    current_password: str = Field(min_length=1, max_length=256)

    @field_validator("community_ro", mode="before")
    @classmethod
    def _blank_community_means_keep(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value


class FreshnessMeta(BaseModel):
    last_poll_at: UtcDateTime | None
    last_success_at: UtcDateTime | None
    data_stale: bool
    stale_after_seconds: float
    poll_interval_seconds: int
    device_status: str
    poll_duration_ms: int | None
    last_error: str | None = None


class BoardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slot: int
    board_type: str | None
    board_desc: str | None
    work_mode: str | None
    status: str
    software_version: str | None
    serial: str | None
    temperature_c: float | None
    cpu_percent: float | None
    memory_percent: float | None
    power_w: float | None
    updated_at: UtcDateTime | None


class PortOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    board_slot: int
    port_no: int
    port_type: str
    name: str
    admin_status: str
    oper_status: str
    onu_total_count: int
    onu_online_count: int
    tx_power_dbm: float | None
    updated_at: UtcDateTime | None


class OnuOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    board_slot: int
    port_no: int
    onu_id: int
    sn: str
    model: str | None
    description: str | None
    online_state: str
    last_state_change_at: UtcDateTime | None
    last_seen_at: UtcDateTime | None
    distance_m: int | None
    rx_dbm: float | None
    tx_dbm: float | None
    olt_rx_dbm: float | None


class OnuEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_state: str
    to_state: str
    changed_at: UtcDateTime | None
    source: str


class OnuDetailOut(OnuOut):
    events: list[OnuEventOut] = []


class OverviewSummary(BaseModel):
    slots_total: int
    boards_present: int
    boards_normal: int
    boards_abnormal: int
    pon_total: int
    pon_up: int
    onu_total: int
    onu_online: int
    onu_offline: int
    onu_unknown: int


class OverviewOut(BaseModel):
    device: DeviceOut
    summary: OverviewSummary
    boards: list[BoardOut]
    ports: list[PortOut]
    offline_onus: list[OnuOut] = []


class BoardListOut(BaseModel):
    items: list[BoardOut]
    meta: FreshnessMeta


class PortListOut(BaseModel):
    items: list[PortOut]
    meta: FreshnessMeta


class OnuListOut(BaseModel):
    items: list[OnuOut]
    total: int
    page: int
    page_size: int
    meta: FreshnessMeta


class HealthOut(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    database: Literal["ok"] = "ok"
    poller_running: bool
