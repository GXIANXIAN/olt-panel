from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.timeutils import utc_now
from app.models import Device, MetricPoint, Onu, Port
from app.services.metrics import (
    DEVICE_METRICS,
    METRIC_LABELS,
    ONU_METRICS,
    PORT_METRICS,
    RESOLUTION_1H,
    RESOLUTION_1M,
    RESOLUTION_RAW,
)

RANGE_SECONDS: dict[str, int] = {
    "1h": 3600,
    "24h": 86400,
    "7d": 7 * 86400,
    "30d": 30 * 86400,
}

_DEVICE_SERIES = (
    "device.cpu_percent",
    "device.memory_percent",
    "device.temperature_c",
    "device.frame_power_w",
    "device.onu_online",
    "device.onu_total",
    "device.pon_up",
    "device.pon_total",
)
_PORT_SERIES = ("port.online_onus", "port.tx_power_dbm")
_ONU_SERIES = ("onu.rx_dbm", "onu.tx_dbm", "onu.olt_rx_dbm", "onu.distance_m")


class TrendError(ValueError):
    pass


def parse_utc(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise TrendError("时间格式无效，请使用 ISO 8601 时间") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).replace(tzinfo=None)


def resolve_window(
    range_key: str,
    start: str | None,
    end: str | None,
    *,
    now: datetime | None = None,
) -> tuple[datetime, datetime, str, str]:
    now = now or utc_now()
    key = (range_key or "24h").strip()
    if key == "custom":
        if not start or not end:
            raise TrendError("自定义范围需要同时提供开始与结束时间")
        begin = parse_utc(start)
        finish = parse_utc(end)
        if finish <= begin:
            raise TrendError("结束时间必须晚于开始时间")
        if finish - begin > timedelta(days=366):
            raise TrendError("查询范围不能超过 366 天")
    else:
        if key not in RANGE_SECONDS:
            raise TrendError("时间范围只能是 1h、24h、7d、30d 或 custom")
        finish = now
        begin = now - timedelta(seconds=RANGE_SECONDS[key])
    span = (finish - begin).total_seconds()
    if span <= 6 * 3600:
        resolution = RESOLUTION_RAW
    elif span <= 2 * 86400:
        resolution = RESOLUTION_1M
    else:
        resolution = RESOLUTION_1H
    return begin, finish, resolution, key


def bucket_seconds_for(resolution: str) -> int:
    return {RESOLUTION_RAW: 0, RESOLUTION_1M: 60, RESOLUTION_1H: 3600}.get(resolution, 0)


def build_trends(
    db: Session,
    *,
    start: datetime,
    end: datetime,
    resolution: str,
    range_key: str,
    now: datetime | None = None,
) -> dict:
    device = db.scalar(select(Device).order_by(Device.id).limit(1))
    if device is None:
        return {
            "range_start": start,
            "range_end": end,
            "range_key": range_key,
            "resolution": resolution,
            "bucket_seconds": bucket_seconds_for(resolution),
            "series": [],
            "onus": [],
            "generated_at": now or utc_now(),
        }
    allowed = set(DEVICE_METRICS) | set(PORT_METRICS) | set(ONU_METRICS)
    rows = db.execute(
        select(MetricPoint.metric, MetricPoint.entity_id, MetricPoint.ts, MetricPoint.value)
        .where(
            MetricPoint.resolution == resolution,
            MetricPoint.ts >= start,
            MetricPoint.ts <= end,
            MetricPoint.metric.in_(allowed),
        )
        .order_by(MetricPoint.ts.asc())
    ).all()
    grouped: dict[tuple[str, str], list[dict]] = {}
    for metric, entity_id, ts, value in rows:
        grouped.setdefault((metric, entity_id), []).append({"ts": ts, "value": float(value)})

    series: list[dict] = []
    device_entity = f"device:{device.id}"

    def add_series(metric: str, entity_id: str, *, label: str, group: str, key: str) -> None:
        points = grouped.get((metric, entity_id))
        if not points:
            return
        base_label, unit = METRIC_LABELS.get(metric, (metric, ""))
        series.append(
            {
                "key": key,
                "metric": metric,
                "entity_key": entity_id,
                "group": group,
                "label": label or base_label,
                "unit": unit,
                "points": points,
            }
        )

    for metric in _DEVICE_SERIES:
        add_series(
            metric,
            device_entity,
            label=METRIC_LABELS[metric][0],
            group="device",
            key=f"device:{metric}",
        )

    ports = list(
        db.scalars(
            select(Port).where(Port.device_id == device.id).order_by(Port.board_slot, Port.port_no)
        ).all()
    )
    for port in ports:
        entity = f"port:{port.board_slot}:{port.port_no}"
        add_series(
            "port.online_onus",
            entity,
            label=f"PON {port.name} 在线 ONU",
            group="port",
            key=f"{entity}:online_onus",
        )
        add_series(
            "port.tx_power_dbm",
            entity,
            label=f"PON {port.name} 发光功率",
            group="port",
            key=f"{entity}:tx_power",
        )

    onus = list(
        db.scalars(
            select(Onu)
            .where(Onu.device_id == device.id)
            .order_by(Onu.board_slot, Onu.port_no, Onu.onu_id)
        ).all()
    )
    onu_refs = []
    for onu in onus:
        entity = f"onu:{onu.sn}"
        name = onu.description or onu.sn
        onu_refs.append(
            {
                "id": onu.id,
                "sn": onu.sn,
                "description": onu.description,
                "model": onu.model,
                "online_state": onu.online_state,
            }
        )
        for metric in _ONU_SERIES:
            base_label = METRIC_LABELS[metric][0]
            add_series(
                metric,
                entity,
                label=f"{name} · {base_label}",
                group="onu",
                key=f"{entity}:{metric.split('.', 1)[1]}",
            )
    return {
        "range_start": start,
        "range_end": end,
        "range_key": range_key,
        "resolution": resolution,
        "bucket_seconds": bucket_seconds_for(resolution),
        "series": series,
        "onus": onu_refs,
        "generated_at": now or utc_now(),
    }
