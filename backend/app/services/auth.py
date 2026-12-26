from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    hash_password,
    hash_token,
    new_token,
    tokens_equal,
    verify_password,
)
from app.core.timeutils import utc_now
from app.models import AuditLog, User, UserSession


@dataclass
class AuthContext:
    user: User
    session: UserSession


@lru_cache
def _dummy_hash() -> str:
    # Cost is paid once; it equalizes timing for unknown usernames.
    return hash_password("not-a-real-password-3901")


class LoginThrottle:
    """Small in-process failed-login limiter (single-worker deployment)."""

    def __init__(self) -> None:
        self._events: dict[str, list[float]] = {}

    def _recent(self, key: str, now: float) -> list[float]:
        window = get_settings().login_window_minutes * 60
        events = [ts for ts in self._events.get(key, []) if now - ts < window]
        if events:
            self._events[key] = events
        else:
            self._events.pop(key, None)
        return events

    def is_locked(self, key: str) -> tuple[bool, int]:
        settings = get_settings()
        now = time.monotonic()
        events = self._recent(key, now)
        if len(events) < settings.login_max_attempts:
            return False, 0
        latest = events[-1]
        lock_seconds = settings.login_lock_minutes * 60
        remaining = int(lock_seconds - (now - latest))
        if remaining > 0:
            return True, remaining
        return False, 0

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        self._recent(key, now)
        self._events.setdefault(key, []).append(now)

    def clear(self, key: str) -> None:
        self._events.pop(key, None)

    def reset(self) -> None:
        self._events.clear()


login_throttle = LoginThrottle()


def client_key(client_ip: str | None, username: str) -> str:
    return f"{(client_ip or 'unknown').strip().lower()}|{username.strip().lower()}"


def _audit(
    db: Session,
    *,
    action: str,
    result: str,
    client_ip: str | None,
    user_id: int | None = None,
    username: str | None = None,
    target: str | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            username=username,
            client_ip=client_ip,
            action=action,
            target=target,
            result=result,
        )
    )


def record_audit(
    db: Session,
    *,
    action: str,
    result: str,
    client_ip: str | None,
    user_id: int | None = None,
    username: str | None = None,
    target: str | None = None,
    params_sanitized: str | None = None,
) -> None:
    """Record an audit event. Callers must only pass redacted parameters."""
    db.add(
        AuditLog(
            user_id=user_id,
            username=username,
            client_ip=client_ip,
            action=action,
            target=target[:200] if target else None,
            params_sanitized=params_sanitized,
            result=result,
        )
    )


@dataclass
class LoginResult:
    status: str  # ok | invalid | locked | disabled
    user: User | None = None
    session_token: str | None = None
    csrf_token: str | None = None
    retry_after: int = 0


def authenticate(
    db: Session, username: str, password: str, client_ip: str | None
) -> LoginResult:
    settings = get_settings()
    username = username.strip()
    key = client_key(client_ip, username)
    locked, retry_after = login_throttle.is_locked(key)
    if locked:
        _audit(
            db,
            action="login",
            result="locked",
            client_ip=client_ip,
            username=username,
        )
        db.commit()
        return LoginResult(status="locked", retry_after=retry_after)

    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        verify_password(password, _dummy_hash())
        login_throttle.record_failure(key)
        _audit(
            db,
            action="login",
            result="failure",
            client_ip=client_ip,
            username=username,
        )
        db.commit()
        return LoginResult(status="invalid")

    if not verify_password(password, user.password_hash):
        login_throttle.record_failure(key)
        _audit(
            db,
            action="login",
            result="failure",
            client_ip=client_ip,
            user_id=user.id,
            username=user.username,
        )
        db.commit()
        return LoginResult(status="invalid")

    if user.disabled:
        _audit(
            db,
            action="login",
            result="disabled",
            client_ip=client_ip,
            user_id=user.id,
            username=user.username,
        )
        db.commit()
        return LoginResult(status="disabled")

    now = utc_now()
    login_throttle.clear(key)
    user.last_login_at = now
    raw_token = new_token()
    csrf_token = new_token()
    row = UserSession(
        token_hash=hash_token(raw_token),
        user_id=user.id,
        csrf_token=csrf_token,
        client_ip=client_ip,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(hours=settings.session_absolute_hours),
    )
    db.add(row)
    _audit(
        db,
        action="login",
        result="success",
        client_ip=client_ip,
        user_id=user.id,
        username=user.username,
    )
    db.commit()
    db.refresh(user)
    db.refresh(row)
    return LoginResult(
        status="ok", user=user, session_token=raw_token, csrf_token=csrf_token
    )


def resolve_session(db: Session, raw_token: str | None) -> AuthContext | None:
    if not raw_token:
        return None
    settings = get_settings()
    now = utc_now()
    row = db.scalar(
        select(UserSession).where(UserSession.token_hash == hash_token(raw_token))
    )
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        return None
    user = db.get(User, row.user_id)
    if user is None or user.disabled:
        return None
    idle_limit = timedelta(minutes=settings.session_idle_minutes)
    if now - row.last_seen_at > idle_limit:
        row.revoked_at = now
        db.commit()
        return None
    if now - row.last_seen_at > timedelta(seconds=30):
        row.last_seen_at = now
        db.commit()
    return AuthContext(user=user, session=row)


def check_csrf(auth: AuthContext, header_token: str | None) -> bool:
    return tokens_equal(auth.session.csrf_token, header_token)


def revoke_session(db: Session, auth: AuthContext, client_ip: str | None) -> None:
    auth.session.revoked_at = utc_now()
    _audit(
        db,
        action="logout",
        result="ok",
        client_ip=client_ip,
        user_id=auth.user.id,
        username=auth.user.username,
    )
    db.commit()


def set_password_for_user(db: Session, user: User, password: str) -> None:
    user.password_hash = hash_password(password)
    user.updated_at = utc_now()
    db.commit()
