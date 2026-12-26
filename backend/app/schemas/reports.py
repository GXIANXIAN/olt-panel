from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.monitoring import UtcDateTime


class ReportGenerateRequest(BaseModel):
    report_type: Literal["online", "optical", "offline", "alerts", "daily"] = "daily"
    start: str | None = None
    end: str | None = None
    board_slot: int | None = Field(default=None, ge=0, le=255)
    port_no: int | None = Field(default=None, ge=0, le=255)


class ReportExportOut(BaseModel):
    id: int
    report_type: str
    report_name: str
    period_from: UtcDateTime
    period_to: UtcDateTime
    file_name: str
    file_size: int
    row_count: int | None
    created_by: str
    created_at: UtcDateTime


class BackupOut(BaseModel):
    id: int
    file_name: str
    file_size: int
    kind: str
    status: str
    error: str | None
    created_at: UtcDateTime
