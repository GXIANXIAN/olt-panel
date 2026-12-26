from __future__ import annotations

import csv
import io
import json

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import asc, desc, func, or_, select

from app.api.deps import AdminRead, DbDep, get_client_ip
from app.models import AuditLog
from app.schemas.users import AuditListOut, AuditLogOut
from app.services import users as user_svc
from app.services.auth import record_audit

router = APIRouter(prefix="/audit", tags=["audit"])


def _filters(
    *,
    action: str | None,
    username: str | None,
    result: str | None,
    q: str | None,
    start: str | None,
    end: str | None,
):
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if username:
        stmt = stmt.where(AuditLog.username.ilike(f"%{username.strip()}%"))
    if result:
        stmt = stmt.where(AuditLog.result == result)
    text = (q or "").strip()
    if text:
        like = f"%{text}%"
        stmt = stmt.where(
            or_(
                AuditLog.target.ilike(like),
                AuditLog.action.ilike(like),
                AuditLog.params_sanitized.ilike(like),
                AuditLog.client_ip.ilike(like),
            )
        )
    begin = user_svc.parse_audit_datetime(start)
    finish = user_svc.parse_audit_datetime(end)
    if begin is not None:
        stmt = stmt.where(AuditLog.ts >= begin)
    if finish is not None:
        stmt = stmt.where(AuditLog.ts <= finish)
    return stmt


@router.get("", response_model=AuditListOut)
def list_audit(
    db: DbDep,
    _auth: AdminRead,
    action: str | None = None,
    username: str | None = None,
    result: str | None = None,
    q: str | None = None,
    start: str | None = None,
    end: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> AuditListOut:
    try:
        stmt = _filters(
            action=action, username=username, result=result, q=q, start=start, end=end
        )
    except user_svc.UserError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = list(
        db.scalars(
            stmt.order_by(desc(AuditLog.ts), desc(AuditLog.id))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    actions = [
        row[0] for row in db.execute(select(AuditLog.action).distinct().order_by(asc(AuditLog.action))).all()
    ]
    return AuditListOut(
        items=[AuditLogOut.model_validate(row, from_attributes=True) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        actions=actions,
    )


@router.get("/export.csv")
def export_audit(
    request: Request,
    db: DbDep,
    auth: AdminRead,
    action: str | None = None,
    username: str | None = None,
    result: str | None = None,
    q: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> Response:
    try:
        stmt = _filters(
            action=action, username=username, result=result, q=q, start=start, end=end
        )
    except user_svc.UserError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    rows = list(
        db.scalars(stmt.order_by(desc(AuditLog.ts), desc(AuditLog.id)).limit(10000)).all()
    )
    record_audit(
        db,
        action="audit.export",
        result="ok",
        client_ip=get_client_ip(request),
        user_id=auth.user.id,
        username=auth.user.username,
        target=f"rows:{len(rows)}",
        params_sanitized=json.dumps(
            {"action": action, "username": username, "result": result}, ensure_ascii=False
        ),
    )
    db.commit()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["时间(UTC)", "用户", "来源IP", "动作", "对象", "结果", "脱敏参数"])
    for row in rows:
        writer.writerow(
            [
                row.ts.isoformat(sep=" ", timespec="seconds") + "Z",
                row.username or "",
                row.client_ip or "",
                row.action,
                row.target or "",
                row.result,
                row.params_sanitized or "",
            ]
        )
    content = "\ufeff" + buf.getvalue()
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audit-export.csv"'},
    )
