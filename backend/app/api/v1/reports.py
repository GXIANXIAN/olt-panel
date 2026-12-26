from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from app.api.deps import DbDep, OperatorAuth, OperatorRead, get_client_ip
from app.models import ReportExport
from app.schemas.reports import ReportExportOut, ReportGenerateRequest
from app.services import reports as svc
from app.services.auth import record_audit

router = APIRouter(prefix="/reports", tags=["reports"])


def _out(row: ReportExport) -> ReportExportOut:
    return ReportExportOut(
        id=row.id,
        report_type=row.report_type,
        report_name=svc.REPORT_TYPES.get(row.report_type, row.report_type),
        period_from=row.period_from,
        period_to=row.period_to,
        file_name=row.file_name,
        file_size=row.file_size,
        row_count=row.row_count,
        created_by=row.created_by,
        created_at=row.created_at,
    )


@router.get("", response_model=list[ReportExportOut])
def list_reports(db: DbDep, _auth: OperatorRead) -> list[ReportExportOut]:
    return [_out(row) for row in svc.list_exports(db)]


@router.post("/generate", response_model=ReportExportOut)
def generate_report(
    payload: ReportGenerateRequest,
    request: Request,
    db: DbDep,
    auth: OperatorAuth,
) -> ReportExportOut:
    try:
        row = svc.generate_report(
            db,
            report_type=payload.report_type,
            start=payload.start,
            end=payload.end,
            board_slot=payload.board_slot,
            port_no=payload.port_no,
            actor_id=auth.user.id,
            actor_username=auth.user.username,
            client_ip=get_client_ip(request),
            notify=True,
        )
    except svc.ReportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return _out(row)


@router.get("/{report_id}/download")
def download_report(
    report_id: int,
    request: Request,
    db: DbDep,
    auth: OperatorRead,
):
    row = db.get(ReportExport, report_id)
    if row is None:
        raise HTTPException(status_code=404, detail="报表记录不存在")
    try:
        path = svc.export_path(row)
    except svc.ReportError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    record_audit(
        db,
        action="report.download",
        result="ok",
        client_ip=get_client_ip(request),
        user_id=auth.user.id,
        username=auth.user.username,
        target=row.file_name,
    )
    db.commit()
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=row.file_name,
    )
