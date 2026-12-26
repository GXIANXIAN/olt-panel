from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import AdminAuth, AdminRead, DbDep, get_client_ip
from app.schemas.reports import BackupOut
from app.services import backups as svc

router = APIRouter(prefix="/backups", tags=["backups"])


def _out(row) -> BackupOut:
    return BackupOut(
        id=row.id,
        file_name=row.file_name,
        file_size=row.file_size,
        kind=row.kind,
        status=row.status,
        error=row.error,
        created_at=row.created_at,
    )


@router.get("", response_model=list[BackupOut])
def list_backups(db: DbDep, _auth: AdminRead) -> list[BackupOut]:
    return [_out(row) for row in svc.list_backups(db)]


@router.post("", response_model=BackupOut)
def create_backup(request: Request, db: DbDep, auth: AdminAuth) -> BackupOut:
    row = svc.create_backup(
        db,
        kind="manual",
        actor_id=auth.user.id,
        actor_username=auth.user.username,
        client_ip=get_client_ip(request),
    )
    if row.status != "ok":
        raise HTTPException(status_code=500, detail=f"备份失败：{row.error or '未知错误'}")
    return _out(row)
