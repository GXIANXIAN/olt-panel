from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from app.schemas.monitoring import UtcDateTime


class TrendPointOut(BaseModel):
    ts: UtcDateTime
    value: float


class TrendSeriesOut(BaseModel):
    key: str
    metric: str
    entity_key: str
    group: Literal["device", "port", "onu"]
    label: str
    unit: str
    points: list[TrendPointOut]


class TrendOnuRefOut(BaseModel):
    id: int
    sn: str
    description: str | None
    model: str | None
    online_state: str


class TrendsOut(BaseModel):
    range_start: UtcDateTime
    range_end: UtcDateTime
    range_key: str
    resolution: str
    bucket_seconds: int
    series: list[TrendSeriesOut]
    onus: list[TrendOnuRefOut]
    generated_at: UtcDateTime
