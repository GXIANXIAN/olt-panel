from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response

from app.api.deps import CsrfAuth, CurrentAuth, DbDep, get_client_ip
from app.core.config import get_settings
from app.schemas.auth import AuthResponse, LoginRequest, LogoutResponse, UserOut
from app.schemas.users import ChangePasswordRequest
from app.services.auth import authenticate, revoke_session
from app.services.users import UserError
from app.services.users import change_password as change_user_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbDep,
) -> AuthResponse:
    result = authenticate(db, payload.username, payload.password, get_client_ip(request))
    if result.status == "locked":
        raise HTTPException(
            status_code=429,
            detail="登录失败次数过多，请稍后再试",
            headers={"Retry-After": str(max(1, result.retry_after))},
        )
    if result.status != "ok" or result.user is None or not result.session_token:
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    settings = get_settings()
    response.set_cookie(
        key=settings.cookie_name,
        value=result.session_token,
        max_age=settings.session_absolute_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return AuthResponse(
        user=UserOut.model_validate(result.user),
        csrf_token=result.csrf_token or "",
    )


@router.get("/me", response_model=AuthResponse)
def me(auth: CurrentAuth) -> AuthResponse:
    return AuthResponse(
        user=UserOut.model_validate(auth.user),
        csrf_token=auth.session.csrf_token,
    )


@router.post("/logout", response_model=LogoutResponse)
def logout(
    request: Request,
    response: Response,
    auth: CsrfAuth,
    db: DbDep,
) -> LogoutResponse:
    revoke_session(db, auth, get_client_ip(request))
    settings = get_settings()
    response.delete_cookie(
        key=settings.cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    return LogoutResponse()


@router.post("/change-password", response_model=dict)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    auth: CsrfAuth,
    db: DbDep,
) -> dict:
    try:
        change_user_password(
            db,
            auth.user.id,
            current_password=payload.current_password,
            new_password=payload.new_password,
            keep_session_id=auth.session.id,
            client_ip=get_client_ip(request),
        )
    except UserError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"ok": True}
