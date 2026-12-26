from __future__ import annotations

import json
import re
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.security import (
    hash_password,
    password_strength_error,
    verify_password,
)
from app.core.timeutils import utc_now
from app.models import User, UserSession
from app.services.auth import record_audit

ROLES = ("admin", "operator", "viewer")
ROLE_LABELS = {"admin": "管理员", "operator": "操作员", "viewer": "只读查看"}
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class UserError(ValueError):
    pass


def _validate_password(password: str) -> None:
    if len(password) > 128:
        raise UserError("密码不能超过 128 个字符")
    error = password_strength_error(password)
    if error:
        raise UserError(error)


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id)).all())


def get_user(db: Session, user_id: int) -> User:
    row = db.get(User, user_id)
    if row is None:
        raise UserError("用户不存在")
    return row


def _active_admin_count(db: Session, *, exclude_id: int | None = None) -> int:
    stmt = select(func.count()).select_from(User).where(
        User.role == "admin", User.disabled.is_(False)
    )
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    return int(db.scalar(stmt) or 0)


def create_user(
    db: Session,
    *,
    username: str,
    password: str,
    role: str,
    actor_id: int,
    actor_username: str,
    client_ip: str | None,
) -> User:
    username = username.strip()
    if not _USERNAME_RE.fullmatch(username):
        raise UserError("用户名需为 3–32 位字母、数字、点、下划线或短横线")
    if role not in ROLES:
        raise UserError("角色无效")
    _validate_password(password)
    if db.scalar(select(User).where(User.username == username)) is not None:
        raise UserError("用户名已存在")
    user = User(
        username=username,
        password_hash=hash_password(password),
        role=role,
        disabled=False,
    )
    db.add(user)
    db.flush()
    record_audit(
        db,
        action="user.create",
        result="ok",
        client_ip=client_ip,
        user_id=actor_id,
        username=actor_username,
        target=f"user:{user.id}:{username}",
        params_sanitized=json.dumps({"role": role}, ensure_ascii=False),
    )
    db.commit()
    db.refresh(user)
    return user


def update_user(
    db: Session,
    user_id: int,
    *,
    role: str | None,
    disabled: bool | None,
    actor_id: int,
    actor_username: str,
    client_ip: str | None,
) -> User:
    user = get_user(db, user_id)
    new_role = user.role if role is None else role
    new_disabled = user.disabled if disabled is None else disabled
    if new_role not in ROLES:
        raise UserError("角色无效")
    if user.id == actor_id:
        if new_disabled:
            raise UserError("不能禁用当前登录账号")
        if new_role != user.role:
            raise UserError("不能修改当前登录账号的角色")
    if user.role == "admin" and not user.disabled and (
        new_role != "admin" or new_disabled
    ):
        if _active_admin_count(db, exclude_id=user.id) == 0:
            raise UserError("至少保留一个启用的 admin 账号")
    changed = {}
    if new_role != user.role:
        changed["role"] = {"old": user.role, "new": new_role}
        user.role = new_role
    if new_disabled != user.disabled:
        changed["disabled"] = {"old": user.disabled, "new": new_disabled}
        user.disabled = new_disabled
    if not changed:
        return user
    user.updated_at = utc_now()
    if new_disabled:
        db.execute(
            update(UserSession)
            .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=utc_now())
        )
    record_audit(
        db,
        action="user.update",
        result="ok",
        client_ip=client_ip,
        user_id=actor_id,
        username=actor_username,
        target=f"user:{user.id}:{user.username}",
        params_sanitized=json.dumps(changed, ensure_ascii=False),
    )
    db.commit()
    db.refresh(user)
    return user


def reset_password(
    db: Session,
    user_id: int,
    *,
    new_password: str,
    actor_id: int,
    actor_username: str,
    client_ip: str | None,
) -> User:
    user = get_user(db, user_id)
    _validate_password(new_password)
    user.password_hash = hash_password(new_password)
    user.updated_at = utc_now()
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=utc_now())
    )
    record_audit(
        db,
        action="user.reset_password",
        result="ok",
        client_ip=client_ip,
        user_id=actor_id,
        username=actor_username,
        target=f"user:{user.id}:{user.username}",
    )
    db.commit()
    db.refresh(user)
    return user


def change_password(
    db: Session,
    user_id: int,
    *,
    current_password: str,
    new_password: str,
    keep_session_id: int | None,
    client_ip: str | None,
) -> None:
    user = get_user(db, user_id)
    if not verify_password(current_password, user.password_hash):
        raise UserError("当前密码不正确")
    _validate_password(new_password)
    if verify_password(new_password, user.password_hash):
        raise UserError("新密码不能与当前密码相同")
    user.password_hash = hash_password(new_password)
    user.updated_at = utc_now()
    stmt = update(UserSession).where(
        UserSession.user_id == user.id, UserSession.revoked_at.is_(None)
    )
    if keep_session_id is not None:
        stmt = stmt.where(UserSession.id != keep_session_id)
    db.execute(stmt.values(revoked_at=utc_now()))
    record_audit(
        db,
        action="user.change_password",
        result="ok",
        client_ip=client_ip,
        user_id=user.id,
        username=user.username,
        target=f"user:{user.id}",
    )
    db.commit()


def parse_audit_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    from app.services.trends import TrendError, parse_utc

    try:
        return parse_utc(value)
    except TrendError as exc:
        raise UserError(str(exc)) from exc
