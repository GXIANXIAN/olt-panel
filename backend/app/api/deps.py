from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.services.auth import AuthContext, check_csrf, resolve_session

DbDep = Annotated[Session, Depends(get_db)]


def get_client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def get_current_auth(request: Request, db: DbDep) -> AuthContext:
    raw_token = request.cookies.get(get_settings().cookie_name)
    auth = resolve_session(db, raw_token)
    if auth is None:
        raise HTTPException(status_code=401, detail="请先登录")
    return auth


CurrentAuth = Annotated[AuthContext, Depends(get_current_auth)]


def require_csrf_auth(
    auth: CurrentAuth,
    x_csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
) -> AuthContext:
    if not check_csrf(auth, x_csrf_token):
        raise HTTPException(status_code=403, detail="CSRF 校验失败，请刷新页面后重试")
    return auth


CsrfAuth = Annotated[AuthContext, Depends(require_csrf_auth)]


def _roles_csrf(*roles: str):
    def dependency(auth: CsrfAuth) -> AuthContext:
        if auth.user.role not in roles:
            raise HTTPException(status_code=403, detail="当前账号角色无权执行此操作")
        return auth

    return dependency


def _roles_read(*roles: str):
    def dependency(auth: CurrentAuth) -> AuthContext:
        if auth.user.role not in roles:
            raise HTTPException(status_code=403, detail="当前账号角色无权访问此内容")
        return auth

    return dependency


AdminAuth = Annotated[AuthContext, Depends(_roles_csrf("admin"))]
OperatorAuth = Annotated[AuthContext, Depends(_roles_csrf("admin", "operator"))]
AdminRead = Annotated[AuthContext, Depends(_roles_read("admin"))]
OperatorRead = Annotated[AuthContext, Depends(_roles_read("admin", "operator"))]
