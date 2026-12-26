from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.schemas.monitoring import UtcDateTime


class AlertValueOut(BaseModel):
    key: str
    label: str
    value: int | float
    value_type: str
    unit: str
    min: float | None
    max: float | None
    step: float
    description: str


class SeverityOptionOut(BaseModel):
    value: str
    label: str


class AlertRuleOut(BaseModel):
    rule_type: str
    name: str
    description: str
    enabled: bool
    severity: str
    severity_label: str
    values: list[AlertValueOut]
    severity_options: list[SeverityOptionOut]
    updated_at: UtcDateTime | None
    updated_by: str | None


class AlertOut(BaseModel):
    id: int
    rule_type: str
    rule_name: str
    dedup_key: str
    entity_key: str
    entity_label: str
    severity: str
    severity_label: str
    status: str
    status_label: str
    message: str
    details: dict[str, Any] | None = None
    rule_params: dict[str, Any] | None = None
    first_seen_at: UtcDateTime
    last_seen_at: UtcDateTime
    resolved_at: UtcDateTime | None
    resolved_by: str | None
    resolution: str | None
    acknowledged_at: UtcDateTime | None
    acknowledged_by: str | None
    ignored_at: UtcDateTime | None
    ignored_by: str | None
    ignore_reason: str | None
    created_at: UtcDateTime
    updated_at: UtcDateTime


class AlertCountsOut(BaseModel):
    active: int = 0
    acknowledged: int = 0
    ignored: int = 0
    resolved: int = 0
    open: int = 0


class AlertListOut(BaseModel):
    items: list[AlertOut]
    total: int
    page: int
    page_size: int
    counts: AlertCountsOut


class AlertActionRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


class AlertRuleValueUpdateRequest(BaseModel):
    value: int | float | str


class AlertRuleToggleRequest(BaseModel):
    enabled: bool


class AlertRuleOverrideOut(BaseModel):
    model: str
    params: dict[str, Any]
    updated_at: UtcDateTime | None
    updated_by: str | None


class AlertRuleOverrideRequest(BaseModel):
    model: str = Field(min_length=1, max_length=64)
    values: dict[str, int | float | str]


class NotificationOut(BaseModel):
    id: int
    category: str
    title: str
    message: str
    link: str | None
    created_at: UtcDateTime
    read_at: UtcDateTime | None
    read_by: str | None


class NotificationListOut(BaseModel):
    items: list[NotificationOut]
    unread: int


class NotificationChannelOut(BaseModel):
    id: int
    channel_type: str
    name: str
    enabled: bool
    configured: bool
    updated_at: UtcDateTime | None


class OkOut(BaseModel):
    ok: bool = True
