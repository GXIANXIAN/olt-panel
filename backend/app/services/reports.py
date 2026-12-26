from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.timeutils import utc_now
from app.models import (
    Alert,
    Device,
    MetricPoint,
    Onu,
    Port,
    ReportExport,
)
from app.services import alert_rules
from app.services import alerts as alert_svc
from app.services.auth import record_audit
from app.services.notifications import create_notification
from app.services.trends import TrendError, parse_utc

REPORT_TYPES = {
    "online": "ONU 在线率报表",
    "optical": "ONU 光功率报表",
    "offline": "离线 ONU 清单",
    "alerts": "告警汇总",
    "daily": "每日综合日报",
}

_HEADER_FILL = PatternFill("solid", fgColor="163A36")
_HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
_TITLE_FONT = Font(bold=True, size=14, color="163A36")


class ReportError(ValueError):
    pass


def _resolve_period(start: str | None, end: str | None, now: datetime) -> tuple[datetime, datetime]:
    if not start and not end:
        return now - timedelta(hours=24), now
    if not start or not end:
        raise ReportError("自定义报表时间需要同时提供开始与结束时间")
    begin = parse_utc(start)
    finish = parse_utc(end)
    if finish <= begin:
        raise ReportError("结束时间必须晚于开始时间")
    if finish - begin > timedelta(days=366):
        raise ReportError("报表周期不能超过 366 天")
    return begin, finish


def _sheet(wb: Workbook, name: str, headers: list[str], *, title: str | None = None):
    ws = wb.create_sheet(name)
    row = 1
    if title:
        ws.cell(row=1, column=1, value=title).font = _TITLE_FONT
        row = 3
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col, value=header)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(col)].width = max(12, min(36, len(str(header)) * 2 + 6))
    ws.freeze_panes = ws.cell(row=row + 1, column=1)
    return ws, row + 1


def _append(ws, row: int, values: list[Any]) -> int:
    for col, value in enumerate(values, 1):
        ws.cell(row=row, column=col, value=_safe_cell(value))
    return row + 1


def _safe_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula injection from OLT/user-controlled text."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _finish(ws, last_row: int, header_row: int) -> None:
    if last_row > header_row:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(ws.max_column)}{last_row - 1}"


def _fmt_ts(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.strftime("%Y-%m-%d %H:%M:%S") + " UTC"


def _selected_ports(db: Session, device_id: int, board_slot: int | None, port_no: int | None) -> list[Port]:
    stmt = select(Port).where(Port.device_id == device_id)
    if board_slot is not None:
        stmt = stmt.where(Port.board_slot == board_slot)
    if port_no is not None:
        stmt = stmt.where(Port.port_no == port_no)
    return list(db.scalars(stmt.order_by(Port.board_slot, Port.port_no)).all())


def _selected_onus(db: Session, device_id: int, board_slot: int | None, port_no: int | None) -> list[Onu]:
    stmt = select(Onu).where(Onu.device_id == device_id)
    if board_slot is not None:
        stmt = stmt.where(Onu.board_slot == board_slot)
    if port_no is not None:
        stmt = stmt.where(Onu.port_no == port_no)
    return list(db.scalars(stmt.order_by(Onu.board_slot, Onu.port_no, Onu.onu_id)).all())


def _add_online_sheet(wb: Workbook, db: Session, device_id: int, start: datetime, end: datetime, board_slot: int | None, port_no: int | None) -> int:
    ws, header_row = _sheet(
        wb,
        "ONU在线率",
        ["范围", "板卡", "PON口", "端口名", "平均在线ONU", "平均ONU总数", "在线率%", "采样点数", "数据来源"],
        title="ONU 在线率报表",
    )
    ports = _selected_ports(db, device_id, board_slot, port_no)
    span_days = (end - start).total_seconds() / 86400
    resolution = "raw" if span_days <= 6 else ("1m" if span_days <= 30 else "1h")
    entities = [f"port:{p.board_slot}:{p.port_no}" for p in ports]
    agg: dict[tuple[str, str], tuple[float, int]] = {}
    if entities:
        for entity_id, metric, avg_value, count in db.execute(
            select(
                MetricPoint.entity_id,
                MetricPoint.metric,
                func.avg(MetricPoint.value),
                func.count(),
            )
            .where(
                MetricPoint.resolution == resolution,
                MetricPoint.ts >= start,
                MetricPoint.ts <= end,
                MetricPoint.metric.in_(("port.online_onus", "port.onu_total")),
                MetricPoint.entity_id.in_(entities),
            )
            .group_by(MetricPoint.entity_id, MetricPoint.metric)
        ).all():
            agg[(entity_id, metric)] = (float(avg_value), int(count))
    row = header_row
    total_online = total_total = 0.0
    rows_written = 0
    for port in ports:
        entity = f"port:{port.board_slot}:{port.port_no}"
        online_pair = agg.get((entity, "port.online_onus"))
        total_pair = agg.get((entity, "port.onu_total"))
        if online_pair and total_pair:
            online_avg, total_avg = online_pair[0], total_pair[0]
            samples = min(online_pair[1], total_pair[1])
            source = f"历史 {resolution}"
        else:
            online_avg = float(port.onu_online_count)
            total_avg = float(port.onu_total_count)
            samples = 0
            source = "当前快照（无历史采样）"
        rate = round(online_avg / total_avg * 100, 2) if total_avg > 0 else None
        total_online += online_avg
        total_total += total_avg
        row = _append(
            ws,
            row,
            [
                "PON口",
                port.board_slot,
                port.port_no,
                port.name,
                round(online_avg, 2),
                round(total_avg, 2),
                rate,
                samples,
                source,
            ],
        )
        rows_written += 1
    device_rate = round(total_online / total_total * 100, 2) if total_total > 0 else None
    row = _append(
        ws,
        row,
        ["设备合计", "全部", "全部", "全部 PON", round(total_online, 2), round(total_total, 2), device_rate, "", "按上述端口汇总"],
    )
    _finish(ws, row, header_row)
    return rows_written + 1


def _add_optical_sheet(wb: Workbook, db: Session, device_id: int, start: datetime, end: datetime, board_slot: int | None, port_no: int | None) -> int:
    ws, header_row = _sheet(
        wb,
        "光功率",
        ["SN", "描述", "板卡", "PON", "ONU ID", "型号", "指标", "最小", "平均", "最大", "最新", "单位", "样本数", "最新时间"],
        title="ONU 光功率 / 测距报表",
    )
    onus = _selected_onus(db, device_id, board_slot, port_no)
    if not onus:
        return 0
    span_days = (end - start).total_seconds() / 86400
    resolution = "raw" if span_days <= 14 else ("1m" if span_days <= 30 else "1h")
    entities = [f"onu:{onu.sn}" for onu in onus]
    metrics = ("onu.rx_dbm", "onu.tx_dbm", "onu.olt_rx_dbm", "onu.distance_m")
    agg = {
        (entity, metric): (mn, avg, mx, count)
        for entity, metric, mn, avg, mx, count in db.execute(
            select(
                MetricPoint.entity_id,
                MetricPoint.metric,
                func.min(MetricPoint.min_value),
                func.avg(MetricPoint.value),
                func.max(MetricPoint.max_value),
                func.count(),
            )
            .where(
                MetricPoint.resolution == resolution,
                MetricPoint.ts >= start,
                MetricPoint.ts <= end,
                MetricPoint.metric.in_(metrics),
                MetricPoint.entity_id.in_(entities),
            )
            .group_by(MetricPoint.entity_id, MetricPoint.metric)
        ).all()
    }
    latest_ids = select(func.max(MetricPoint.id)).where(
        MetricPoint.resolution == resolution,
        MetricPoint.ts >= start,
        MetricPoint.ts <= end,
        MetricPoint.metric.in_(metrics),
        MetricPoint.entity_id.in_(entities),
    ).group_by(MetricPoint.entity_id, MetricPoint.metric)
    latest = {
        (row.entity_id, row.metric): row
        for row in db.scalars(select(MetricPoint).where(MetricPoint.id.in_(latest_ids))).all()
    }
    row = header_row
    written = 0
    for onu in onus:
        entity = f"onu:{onu.sn}"
        for metric in metrics:
            data = agg.get((entity, metric))
            if data is None:
                continue
            mn, avg, mx, count = data
            latest_row = latest.get((entity, metric))
            unit = "m" if metric == "onu.distance_m" else "dBm"
            row = _append(
                ws,
                row,
                [
                    onu.sn,
                    onu.description,
                    onu.board_slot,
                    onu.port_no,
                    onu.onu_id,
                    onu.model,
                    metric.split(".", 1)[1],
                    round(float(mn), 2),
                    round(float(avg), 2),
                    round(float(mx), 2),
                    round(float(latest_row.value), 2) if latest_row else None,
                    unit,
                    count,
                    _fmt_ts(latest_row.ts) if latest_row else "",
                ],
            )
            written += 1
    if written == 0:
        row = _append(ws, row, ["所选周期无光功率/测距采样", "", "", "", "", "", "", "", "", "", "", "", "", ""])
        written = 1
    _finish(ws, row, header_row)
    return written


def _add_offline_sheet(wb: Workbook, db: Session, device_id: int, start: datetime, end: datetime, board_slot: int | None, port_no: int | None, now: datetime) -> int:
    ws, header_row = _sheet(
        wb,
        "离线ONU",
        ["SN", "描述", "型号", "板卡", "PON", "ONU ID", "状态", "最后在线", "最后状态变化", "离线时长(分钟)"],
        title="离线 ONU 清单（当前快照）",
    )
    onus = _selected_onus(db, device_id, board_slot, port_no)
    row = header_row
    written = 0
    for onu in onus:
        if onu.online_state == "online":
            continue
        offline_since = onu.last_seen_at or onu.last_state_change_at
        minutes = (
            round((now - offline_since).total_seconds() / 60, 1) if offline_since else None
        )
        row = _append(
            ws,
            row,
            [
                onu.sn,
                onu.description,
                onu.model,
                onu.board_slot,
                onu.port_no,
                onu.onu_id,
                onu.online_state,
                _fmt_ts(onu.last_seen_at),
                _fmt_ts(onu.last_state_change_at),
                minutes,
            ],
        )
        written += 1
    if written == 0:
        row = _append(ws, row, ["当前没有离线 ONU", "", "", "", "", "", "", "", "", ""])
        written = 1
    _finish(ws, row, header_row)
    return written


def _add_alerts_sheet(wb: Workbook, db: Session, start: datetime, end: datetime) -> int:
    ws, header_row = _sheet(
        wb,
        "告警汇总",
        ["ID", "规则", "实体", "级别", "状态", "首次发生", "最近发生", "恢复时间", "解除方式", "确认人", "忽略人", "忽略原因", "消息"],
        title="告警汇总",
    )
    rows = list(
        db.scalars(
            select(Alert)
            .where(Alert.first_seen_at >= start, Alert.first_seen_at <= end)
            .order_by(Alert.first_seen_at.desc(), Alert.id.desc())
            .limit(5000)
        ).all()
    )
    row = header_row
    for alert in rows:
        row = _append(
            ws,
            row,
            [
                alert.id,
                alert_rules.RULE_SPECS.get(alert.rule_type, {}).get("name", alert.rule_type),
                alert.entity_label,
                alert_rules.SEVERITY_LABELS.get(alert.severity, alert.severity),
                alert_svc.STATUS_LABELS.get(alert.status, alert.status),
                _fmt_ts(alert.first_seen_at),
                _fmt_ts(alert.last_seen_at),
                _fmt_ts(alert.resolved_at),
                alert.resolution or "",
                alert.acknowledged_by or "",
                alert.ignored_by or "",
                alert.ignore_reason or "",
                alert.message,
            ],
        )
    if not rows:
        row = _append(ws, row, ["所选周期没有告警", "", "", "", "", "", "", "", "", "", "", "", ""])
    _finish(ws, row, header_row)
    return len(rows)


def _add_overview_sheet(wb: Workbook, db: Session, start: datetime, end: datetime, generated_at: datetime) -> None:
    ws = wb.create_sheet("概览", 0)
    ws.cell(row=1, column=1, value="MA5608T 每日综合日报").font = _TITLE_FONT
    device = db.scalar(select(Device).order_by(Device.id).limit(1))
    counts = alert_svc.alert_counts(db)
    rows: list[tuple[str, Any]] = [
        ("报表周期", f"{_fmt_ts(start)} ～ {_fmt_ts(end)}"),
        ("生成时间", _fmt_ts(generated_at)),
        ("设备", device.name if device else "—"),
        ("管理地址", f"{device.host}:{device.snmp_port}" if device else "—"),
        ("型号 / 固件", f"{device.model or '—'} / {device.firmware or '—'}" if device else "—"),
        ("温度 / CPU / 内存", f"{device.temperature_c} °C / {device.cpu_percent}% / {device.memory_percent}%" if device else "—"),
        ("告警统计", f"活动 {counts['active']} · 已确认 {counts['acknowledged']} · 已忽略 {counts['ignored']} · 已恢复 {counts['resolved']}"),
    ]
    if device:
        onus = list(db.scalars(select(Onu).where(Onu.device_id == device.id)).all())
        ports = list(db.scalars(select(Port).where(Port.device_id == device.id)).all())
        rows.append(
            (
                "当前快照",
                f"ONU 在线 {sum(1 for o in onus if o.online_state == 'online')}/{len(onus)}；"
                f"PON Up {sum(1 for p in ports if p.oper_status == 'up')}/{len(ports)}",
            )
        )
    r = 3
    for key, value in rows:
        ws.cell(row=r, column=1, value=_safe_cell(key)).font = Font(bold=True)
        ws.cell(row=r, column=2, value=_safe_cell(value))
        r += 1
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 95
    ws.cell(row=r + 1, column=1, value="说明：历史指标来自本机 SQLite 采样；周期过短或刚部署时，在线率可能回退使用当前快照并在“数据来源”标明。")
    ws.cell(row=r + 2, column=1, value="时间均按 UTC 记录并展示；所有数据均为只读采集，未向 OLT 写入任何配置。")


def _build_workbook(
    db: Session,
    *,
    report_type: str,
    start: datetime,
    end: datetime,
    board_slot: int | None,
    port_no: int | None,
    now: datetime,
) -> tuple[Workbook, int]:
    device = db.scalar(select(Device).order_by(Device.id).limit(1))
    if device is None:
        raise ReportError("尚未添加 OLT 设备")
    wb = Workbook()
    wb.remove(wb.active)
    row_count = 0
    if report_type == "online":
        row_count = _add_online_sheet(wb, db, device.id, start, end, board_slot, port_no)
    elif report_type == "optical":
        row_count = _add_optical_sheet(wb, db, device.id, start, end, board_slot, port_no)
    elif report_type == "offline":
        row_count = _add_offline_sheet(wb, db, device.id, start, end, board_slot, port_no, now)
    elif report_type == "alerts":
        row_count = _add_alerts_sheet(wb, db, start, end)
    elif report_type == "daily":
        _add_overview_sheet(wb, db, start, end, now)
        row_count = _add_online_sheet(wb, db, device.id, start, end, board_slot, port_no)
        row_count += _add_optical_sheet(wb, db, device.id, start, end, board_slot, port_no)
        row_count += _add_offline_sheet(wb, db, device.id, start, end, board_slot, port_no, now)
        row_count += _add_alerts_sheet(wb, db, start, end)
    else:
        raise ReportError("报表类型无效")
    return wb, row_count


def generate_report(
    db: Session,
    *,
    report_type: str,
    start: str | None = None,
    end: str | None = None,
    board_slot: int | None = None,
    port_no: int | None = None,
    actor_id: int | None,
    actor_username: str,
    client_ip: str | None = None,
    notify: bool = False,
    now: datetime | None = None,
) -> ReportExport:
    if report_type not in REPORT_TYPES:
        raise ReportError("报表类型无效")
    now = now or utc_now()
    try:
        begin, finish = _resolve_period(start, end, now)
    except TrendError as exc:
        raise ReportError(str(exc)) from None
    wb, row_count = _build_workbook(
        db,
        report_type=report_type,
        start=begin,
        end=finish,
        board_slot=board_slot,
        port_no=port_no,
        now=now,
    )
    settings = get_settings()
    settings.ensure_directories()
    exports_dir = (settings.resolved_data_dir / "exports").resolve()
    local_now = now.replace(tzinfo=UTC).astimezone(ZoneInfo(settings.schedule_timezone))
    stamp = local_now.strftime("%Y%m%d-%H%M%S")
    file_name = f"{report_type}-{stamp}.xlsx"
    path = (exports_dir / file_name).resolve()
    if exports_dir not in path.parents:
        raise ReportError("导出路径无效")
    wb.save(path)
    row = ReportExport(
        report_type=report_type,
        period_from=begin,
        period_to=finish,
        file_name=file_name,
        file_size=path.stat().st_size,
        row_count=row_count,
        created_by=actor_username,
        created_at=now,
    )
    db.add(row)
    record_audit(
        db,
        action="report.generate",
        result="ok",
        client_ip=client_ip,
        user_id=actor_id,
        username=actor_username,
        target=file_name,
        params_sanitized=json.dumps(
            {
                "type": report_type,
                "from": begin.isoformat(),
                "to": finish.isoformat(),
                "board_slot": board_slot,
                "port_no": port_no,
                "rows": row_count,
            },
            ensure_ascii=False,
        ),
    )
    if notify:
        create_notification(
            db,
            category="report",
            title="每日综合日报已生成" if report_type == "daily" else "报表已生成",
            message=f"{REPORT_TYPES.get(report_type, report_type)}（{file_name}）已生成，可在报表页下载。",
            link="/reports",
            commit=False,
        )
    db.commit()
    db.refresh(row)
    return row


def generate_daily_report(
    db: Session,
    *,
    now: datetime | None = None,
    actor_username: str = "system",
) -> ReportExport:
    now = now or utc_now()
    return generate_report(
        db,
        report_type="daily",
        start=(now - timedelta(hours=24)).isoformat(),
        end=now.isoformat(),
        actor_id=None,
        actor_username=actor_username,
        notify=True,
        now=now,
    )


def list_exports(db: Session, *, limit: int = 50) -> list[ReportExport]:
    return list(
        db.scalars(
            select(ReportExport)
            .order_by(ReportExport.created_at.desc(), ReportExport.id.desc())
            .limit(max(1, min(limit, 200)))
        ).all()
    )


def export_path(row: ReportExport) -> Path:
    exports_dir = (get_settings().resolved_data_dir / "exports").resolve()
    path = (exports_dir / row.file_name).resolve()
    if exports_dir not in path.parents or not path.is_file():
        raise ReportError("报表文件不存在或已过期")
    return path
