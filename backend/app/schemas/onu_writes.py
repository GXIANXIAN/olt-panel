from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.monitoring import UtcDateTime

OperationKey = Literal[
    "update_description", "reset", "deactivate", "activate", "reregister"
]


class OnuOperationPreviewRequest(BaseModel):
    operation: OperationKey
    params: dict[str, Any] = Field(default_factory=dict)


class OnuOperationCreateRequest(OnuOperationPreviewRequest):
    confirmed: bool = False
    confirm_text: str = Field(default="", max_length=80)
    password: str | None = Field(default=None, max_length=128)
    idempotency_key: str = Field(min_length=8, max_length=80)


class OnuWriteSwitchRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class OnuOperationOut(BaseModel):
    id: int
    device_id: int
    onu_id: int | None
    onu_sn: str
    onu_description: str | None
    operation: str
    operation_label: str
    params: dict[str, Any]
    status: str
    status_label: str
    readback: dict[str, Any] | None
    error: str | None
    requested_by: str
    source_ip: str | None
    idempotency_key: str
    requested_at: UtcDateTime
    started_at: UtcDateTime | None
    finished_at: UtcDateTime | None
    duration_ms: int | None


class OnuOperationListOut(BaseModel):
    items: list[OnuOperationOut]
    total: int
    page: int
    page_size: int


class OnuWriteSwitchOut(BaseModel):
    ok: bool
    paused: bool
    status: dict[str, Any]
