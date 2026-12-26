from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import AdminAuth, AdminRead, DbDep, get_client_ip
from app.schemas.users import (
    PasswordResetRequest,
    UserAdminOut,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.services import users as svc

router = APIRouter(prefix="/users", tags=["users"])


def _out(user) -> UserAdminOut:
    return UserAdminOut(
        id=user.id,
        username=user.username,
        role=user.role,
        disabled=user.disabled,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


@router.get("", response_model=list[UserAdminOut])
def list_users(db: DbDep, _auth: AdminRead) -> list[UserAdminOut]:
    return [_out(row) for row in svc.list_users(db)]


@router.post("", response_model=UserAdminOut)
def create_user(
    payload: UserCreateRequest,
    request: Request,
    db: DbDep,
    auth: AdminAuth,
) -> UserAdminOut:
    try:
        user = svc.create_user(
            db,
            username=payload.username,
            password=payload.password,
            role=payload.role,
            actor_id=auth.user.id,
            actor_username=auth.user.username,
            client_ip=get_client_ip(request),
        )
    except svc.UserError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return _out(user)


@router.patch("/{user_id}", response_model=UserAdminOut)
def update_user(
    user_id: int,
    payload: UserUpdateRequest,
    request: Request,
    db: DbDep,
    auth: AdminAuth,
) -> UserAdminOut:
    try:
        user = svc.update_user(
            db,
            user_id,
            role=payload.role,
            disabled=payload.disabled,
            actor_id=auth.user.id,
            actor_username=auth.user.username,
            client_ip=get_client_ip(request),
        )
    except svc.UserError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return _out(user)


@router.post("/{user_id}/reset-password", response_model=dict)
def reset_password(
    user_id: int,
    payload: PasswordResetRequest,
    request: Request,
    db: DbDep,
    auth: AdminAuth,
) -> dict:
    try:
        user = svc.reset_password(
            db,
            user_id,
            new_password=payload.new_password,
            actor_id=auth.user.id,
            actor_username=auth.user.username,
            client_ip=get_client_ip(request),
        )
    except svc.UserError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"ok": True, "username": user.username}
