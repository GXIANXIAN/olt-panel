from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.deps import CsrfAuth, CurrentAuth, DbDep, get_client_ip
from app.core.security import verify_password
from app.schemas.monitoring import (
    BoardListOut,
    DeviceOut,
    DeviceUpdateRequest,
    OnuDetailOut,
    OnuListOut,
    OverviewOut,
    PortListOut,
)
from app.services import monitoring as svc
from app.services.auth import record_audit
from app.services.device_settings import DeviceSettingsError, update_device_settings

router = APIRouter(tags=["monitoring"])


@router.get("/overview", response_model=OverviewOut)
def overview(db: DbDep, _auth: CurrentAuth) -> OverviewOut:
    result = svc.build_overview(db)
    if result is None:
        raise HTTPException(status_code=404, detail="尚未添加 OLT 设备")
    return result


@router.get("/device", response_model=DeviceOut)
def device(db: DbDep, _auth: CurrentAuth) -> DeviceOut:
    row = svc.get_device(db)
    if row is None:
        raise HTTPException(status_code=404, detail="尚未添加 OLT 设备")
    return svc.device_out(row)


@router.put("/device", response_model=DeviceOut)
def update_device(
    payload: DeviceUpdateRequest,
    request: Request,
    db: DbDep,
    auth: CsrfAuth,
) -> DeviceOut:
    """Change the panel's local OLT polling target (never writes to the OLT).

    Requires an admin session, a matching CSRF token and confirmation with the
    current admin password. The read-only community is write-only: omitted or
    blank keeps the stored encrypted value, and it is never returned.
    """
    row = svc.get_device(db)
    if row is None:
        raise HTTPException(status_code=404, detail="尚未添加 OLT 设备")
    if auth.user.role != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可修改轮询目标")
    if row.mode != "snmp":
        raise HTTPException(status_code=409, detail="当前为模拟模式，不能修改轮询目标")

    client_ip = get_client_ip(request)
    if not verify_password(payload.current_password, auth.user.password_hash):
        record_audit(
            db,
            action="device.update",
            result="denied",
            client_ip=client_ip,
            user_id=auth.user.id,
            username=auth.user.username,
            target=f"{payload.host.strip()}:{payload.snmp_port}",
        )
        db.commit()
        raise HTTPException(status_code=403, detail="管理员密码确认失败")

    try:
        row, target_changed, _name_changed = update_device_settings(
            db,
            row,
            name=payload.name,
            host=payload.host,
            snmp_port=payload.snmp_port,
            community_ro=payload.community_ro,
            client_ip=client_ip,
            user_id=auth.user.id,
            username=auth.user.username,
        )
    except DeviceSettingsError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    if target_changed:
        poller = getattr(request.app.state, "poller", None)
        if poller is not None:
            poller.request_poll_now()
    return svc.device_out(row)


@router.get("/boards", response_model=BoardListOut)
def boards(db: DbDep, _auth: CurrentAuth) -> BoardListOut:
    result = svc.build_boards(db)
    if result is None:
        raise HTTPException(status_code=404, detail="尚未添加 OLT 设备")
    return result


@router.get("/ports", response_model=PortListOut)
def ports(
    db: DbDep,
    _auth: CurrentAuth,
    board_slot: Annotated[int | None, Query(ge=0)] = None,
) -> PortListOut:
    result = svc.build_ports(db, board_slot=board_slot)
    if result is None:
        raise HTTPException(status_code=404, detail="尚未添加 OLT 设备")
    return result


@router.get("/onus", response_model=OnuListOut)
def onus(
    db: DbDep,
    _auth: CurrentAuth,
    board_slot: Annotated[int | None, Query(ge=0)] = None,
    port_no: Annotated[int | None, Query(ge=0)] = None,
    online_state: Literal["online", "offline", "unknown"] | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    sort: Literal["slot", "port", "onu_id", "sn", "description", "state", "last_seen", "rx"] = "slot",
    order: Literal["asc", "desc"] = "asc",
) -> OnuListOut:
    result = svc.build_onu_list(
        db,
        board_slot=board_slot,
        port_no=port_no,
        online_state=online_state,
        q=q,
        page=page,
        page_size=page_size,
        sort=sort,
        order=order,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="尚未添加 OLT 设备")
    return result


@router.get("/onus/{onu_id}", response_model=OnuDetailOut)
def onu_detail(onu_id: int, db: DbDep, _auth: CurrentAuth) -> OnuDetailOut:
    result = svc.build_onu_detail(db, onu_id)
    if result is None:
        raise HTTPException(status_code=404, detail="ONU 不存在")
    return result
