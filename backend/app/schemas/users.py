from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.monitoring import UtcDateTime


class UserAdminOut(BaseModel):
    id: int
    username: str
    role: str
    disabled: bool
    created_at: UtcDateTime
    last_login_at: UtcDateTime | None


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=10, max_length=128)
    role: str = Field(default="viewer", min_length=1, max_length=16)


class UserUpdateRequest(BaseModel):
    role: str | None = Field(default=None, min_length=1, max_length=16)
    disabled: bool | None = None


class PasswordResetRequest(BaseModel):
    new_password: str = Field(min_length=10, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=10, max_length=128)


class OkOut(BaseModel):
    ok: bool = True


class AuditLogOut(BaseModel):
    id: int
    ts: UtcDateTime
    user_id: int | None
    username: str | None
    client_ip: str | None
    action: str
    target: str | None
    params_sanitized: str | None
    result: str


class AuditListOut(BaseModel):
    items: list[AuditLogOut]
    total: int
    page: int
    page_size: int
    actions: list[str]
