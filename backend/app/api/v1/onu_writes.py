from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import (
    AdminAuth,
    DbDep,
    OperatorAuth,
    OperatorRead,
    get_client_ip,
)
from app.core.security import verify_password
from app.models import Onu
from app.schemas.onu_writes import (
    OnuOperationCreateRequest,
    OnuOperationListOut,
    OnuOperationOut,
    OnuOperationPreviewRequest,
    OnuWriteSwitchOut,
    OnuWriteSwitchRequest,
)
from app.services import onu_writes
from app.services.auth import record_audit
from app.services.onu_writes import OnuWriteError

router = APIRouter(tags=["onu-writes"])


def _get_onu(db: Session, onu_id: int) -> Onu:
    onu = db.get(Onu, onu_id)
    if onu is None:
        raise HTTPException(status_code=404, detail="ONU 不存在")
    return onu


def _switch(db: Session, auth, request: Request, *, paused: bool) -> OnuWriteSwitchOut:
    status = onu_writes.set_paused(db, paused, auth=auth, client_ip=get_client_ip(request))
    return OnuWriteSwitchOut(ok=True, paused=status["paused"], status=status)


@router.get("/onu-writes/status")
def write_status(db: DbDep, _auth: OperatorRead) -> dict:
    return onu_writes.get_write_status(db)


@router.post("/onu-writes/pause", response_model=OnuWriteSwitchOut)
def pause_writes(payload: OnuWriteSwitchRequest, request: Request, db: DbDep, auth: AdminAuth):
    if not verify_password(payload.password, auth.user.password_hash):
        record_audit(
            db,
            action="onu.write.switch",
            result="failure",
            client_ip=get_client_ip(request),
            user_id=auth.user.id,
            username=auth.user.username,
            target="onu-writes",
            params_sanitized=json.dumps({"paused": True, "reason": "password"}, ensure_ascii=False),
        )
        db.commit()
        raise HTTPException(status_code=422, detail="当前账号密码验证失败")
    return _switch(db, auth, request, paused=True)


@router.post("/onu-writes/resume", response_model=OnuWriteSwitchOut)
def resume_writes(payload: OnuWriteSwitchRequest, request: Request, db: DbDep, auth: AdminAuth):
    if not verify_password(payload.password, auth.user.password_hash):
        record_audit(
            db,
            action="onu.write.switch",
            result="failure",
            client_ip=get_client_ip(request),
            user_id=auth.user.id,
            username=auth.user.username,
            target="onu-writes",
            params_sanitized=json.dumps({"paused": False, "reason": "password"}, ensure_ascii=False),
        )
        db.commit()
        raise HTTPException(status_code=422, detail="当前账号密码验证失败")
    return _switch(db, auth, request, paused=False)


@router.post("/onus/{onu_id}/operations/preview")
def preview_operation(
    onu_id: int,
    payload: OnuOperationPreviewRequest,
    db: DbDep,
    _auth: OperatorAuth,
) -> dict:
    onu = _get_onu(db, onu_id)
    try:
        return onu_writes.preview_operation(db, onu, payload.operation, payload.params)
    except OnuWriteError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None


@router.post("/onus/{onu_id}/operations", response_model=OnuOperationOut)
def create_operation(
    onu_id: int,
    payload: OnuOperationCreateRequest,
    request: Request,
    db: DbDep,
    auth: OperatorAuth,
) -> OnuOperationOut:
    onu = _get_onu(db, onu_id)
    try:
        op, _created = onu_writes.start_operation(
            db,
            auth=auth,
            onu=onu,
            operation=payload.operation,
            params=payload.params,
            confirmed=payload.confirmed,
            confirm_text=payload.confirm_text,
            password=payload.password,
            idempotency_key=payload.idempotency_key,
            client_ip=get_client_ip(request),
        )
    except OnuWriteError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    return OnuOperationOut(**onu_writes.operation_to_dict(op))


@router.get("/onu-operations", response_model=OnuOperationListOut)
def list_operations(
    db: DbDep,
    _auth: OperatorRead,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> OnuOperationListOut:
    rows, total = onu_writes.list_operations(db, status=status, page=page, page_size=page_size)
    return OnuOperationListOut(
        items=[OnuOperationOut(**onu_writes.operation_to_dict(row)) for row in rows],
        total=total,
        page=max(1, page),
        page_size=min(max(page_size, 1), 100),
    )


@router.get("/onu-operations/{operation_id}", response_model=OnuOperationOut)
def get_operation(operation_id: int, db: DbDep, _auth: OperatorRead) -> OnuOperationOut:
    op = onu_writes.get_operation(db, operation_id)
    if op is None:
        raise HTTPException(status_code=404, detail="操作记录不存在")
    return OnuOperationOut(**onu_writes.operation_to_dict(op))
