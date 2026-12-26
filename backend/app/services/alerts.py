from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.core.timeutils import utc_now
from app.models import (
    Alert,
    AlertCondition,
    AlertRule,
    Device,
    MetricPoint,
)
from app.poller.base import DeviceSnapshot
from app.services.alert_rules import (
    RULE_SPECS,
    effective_optical_params,
    get_rules,
)
from app.services.auth import record_audit
from app.services.settings import get_setting, set_setting

logger = logging.getLogger(__name__)

OPEN_STATUSES = ("active", "acknowledged", "ignored")
STATUS_LABELS = {
    "active": "活动",
    "acknowledged": "已确认",
    "ignored": "已忽略",
    "resolved": "已恢复",
}
BOARD_STATUS_LABELS = {"normal": "正常", "offline": "离线", "fault": "故障", "unknown": "未知"}


class AlertActionError(ValueError):
    """Invalid alert lifecycle action."""


@dataclass(slots=True)
class Observation:
    entity_key: str
    entity_label: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    cycles: int | None = None
    duration_s: int | None = None
    params: dict[str, Any] = field(default_factory=dict)


def _parse_params(rule: AlertRule) -> dict[str, Any]:
    defaults = {p["key"]: p["default"] for p in RULE_SPECS[rule.rule_type]["params"]}
    try:
        data = json.loads(rule.params_json or "{}")
        if isinstance(data, dict):
            defaults.update(data)
    except (TypeError, ValueError):
        pass
    return defaults


def _fmt(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _observations(
    db: Session,
    *,
    device: Device,
    snapshot: DeviceSnapshot | None,
    error: str | None,
    rules: dict[str, AlertRule],
    now: datetime,
) -> dict[str, dict[str, Observation]]:
    device_key = f"device:{device.id}"
    params = {rule_type: _parse_params(rule) for rule_type, rule in rules.items()}

    if snapshot is None or error is not None:
        # On a poll error, only device-level conditions are observable. Rules
        # that depend on board/PON/ONU tables must NOT be treated as "cleared";
        # otherwise a single transient timeout auto-resolves and re-creates all
        # entity alerts. Keep their conditions and open alerts untouched.
        obs: dict[str, dict[str, Observation]] = {}
        if "device_unreachable" in rules:
            obs["device_unreachable"] = {}
            failures = int(params["device_unreachable"].get("failures", 3))
            if device.consecutive_failures >= failures:
                obs["device_unreachable"][device_key] = Observation(
                    entity_key=device_key,
                    entity_label=device.name,
                    message=f"设备 {device.name} 连续 {device.consecutive_failures} 次轮询失败",
                    details={
                        "consecutive_failures": device.consecutive_failures,
                        "last_error": (error or device.last_error or "")[:300],
                    },
                    params=params["device_unreachable"],
                )
        if "data_stale" in rules:
            obs["data_stale"] = {}
            cycles = int(params["data_stale"].get("cycles", 3))
            age = (
                float("inf")
                if device.last_success_at is None
                else max(0.0, (now - device.last_success_at).total_seconds())
            )
            if age > cycles * max(1, device.poll_interval):
                obs["data_stale"][device_key] = Observation(
                    entity_key=device_key,
                    entity_label=device.name,
                    message=f"设备 {device.name} 数据已过期（超过 {cycles} 个轮询周期无成功轮询）",
                    details={
                        "age_seconds": None if age == float("inf") else round(age, 1),
                        "cycles": cycles,
                    },
                    params=params["data_stale"],
                )
        return obs

    obs = {rule_type: {} for rule_type in rules}

    if "board_abnormal" in rules:
        cycles = int(params["board_abnormal"].get("cycles", 1))
        for board in snapshot.boards:
            if not board.board_type or board.status == "normal":
                continue
            status_label = BOARD_STATUS_LABELS.get(board.status, board.status)
            key = f"board:{board.slot}"
            obs["board_abnormal"][key] = Observation(
                entity_key=key,
                entity_label=f"槽位 {board.slot} {board.board_type}",
                message=f"单板 {board.board_type}（槽位 {board.slot}）状态异常：{status_label}",
                details={
                    "slot": board.slot,
                    "board_type": board.board_type,
                    "status": board.status,
                    "work_mode": board.work_mode,
                },
                cycles=cycles,
                params=params["board_abnormal"],
            )

    if "pon_down" in rules:
        cycles = int(params["pon_down"].get("cycles", 1))
        for port in snapshot.ports:
            if port.port_type != "pon" or port.oper_status == "up":
                continue
            key = f"pon:{port.board_slot}:{port.port_no}"
            obs["pon_down"][key] = Observation(
                entity_key=key,
                entity_label=f"PON {port.name}",
                message=f"PON 口 {port.name} 链路状态为 Down",
                details={
                    "board_slot": port.board_slot,
                    "port_no": port.port_no,
                    "oper_status": port.oper_status,
                },
                cycles=cycles,
                params=params["pon_down"],
            )

    if "onu_offline" in rules:
        duration_s = int(params["onu_offline"].get("duration_s", 60))
        for onu in snapshot.onus:
            if onu.online_state != "offline":
                continue
            key = f"onu:{onu.sn}"
            label = onu.description or onu.sn
            obs["onu_offline"][key] = Observation(
                entity_key=key,
                entity_label=label,
                message=f"ONU {label}（{onu.sn}，{onu.board_slot}/{onu.port_no}/{onu.onu_id}）离线",
                details={
                    "sn": onu.sn,
                    "description": onu.description,
                    "board_slot": onu.board_slot,
                    "port_no": onu.port_no,
                    "onu_id": onu.onu_id,
                    "last_state_change_at": (
                        onu.last_state_change_at.isoformat()
                        if onu.last_state_change_at
                        else None
                    ),
                },
                duration_s=duration_s,
                params=params["onu_offline"],
            )

    if "optical" in rules:
        base_params = params["optical"]
        for onu in snapshot.onus:
            if onu.online_state != "online":
                continue
            p = dict(base_params)
            if onu.model:
                p = {**p, **effective_optical_params(db, onu.model)}
            violations: list[str] = []
            details: dict[str, Any] = {
                "sn": onu.sn,
                "description": onu.description,
                "model": onu.model,
                "rx_dbm": onu.rx_dbm,
                "tx_dbm": onu.tx_dbm,
                "olt_rx_dbm": onu.olt_rx_dbm,
            }
            if onu.rx_dbm is not None:
                if onu.rx_dbm < float(p["rx_low_dbm"]):
                    violations.append(
                        f"ONU Rx {_fmt(onu.rx_dbm)} dBm < 低限 {_fmt(p['rx_low_dbm'])} dBm"
                    )
                elif onu.rx_dbm > float(p["rx_high_dbm"]):
                    violations.append(
                        f"ONU Rx {_fmt(onu.rx_dbm)} dBm > 高限 {_fmt(p['rx_high_dbm'])} dBm"
                    )
            if onu.olt_rx_dbm is not None and onu.olt_rx_dbm < float(p["olt_rx_low_dbm"]):
                violations.append(
                    f"OLT Rx {_fmt(onu.olt_rx_dbm)} dBm < 低限 {_fmt(p['olt_rx_low_dbm'])} dBm"
                )
            if onu.tx_dbm is not None:
                if onu.tx_dbm < float(p["tx_low_dbm"]):
                    violations.append(
                        f"ONU Tx {_fmt(onu.tx_dbm)} dBm < 低限 {_fmt(p['tx_low_dbm'])} dBm"
                    )
                elif onu.tx_dbm > float(p["tx_high_dbm"]):
                    violations.append(
                        f"ONU Tx {_fmt(onu.tx_dbm)} dBm > 高限 {_fmt(p['tx_high_dbm'])} dBm"
                    )
            if violations:
                key = f"onu:{onu.sn}"
                label = onu.description or onu.sn
                details["violations"] = violations
                obs["optical"][key] = Observation(
                    entity_key=key,
                    entity_label=label,
                    message=f"ONU {label} 光功率越限：" + "；".join(violations),
                    details=details,
                    cycles=int(p.get("cycles", 2)),
                    params=p,
                )

    if "resource_high" in rules:
        p = params["resource_high"]
        violations = []
        if snapshot.cpu_percent is not None and snapshot.cpu_percent > float(p["cpu_percent"]):
            violations.append(
                f"CPU {_fmt(snapshot.cpu_percent)}% > {_fmt(p['cpu_percent'])}%"
            )
        if (
            snapshot.memory_percent is not None
            and snapshot.memory_percent > float(p["memory_percent"])
        ):
            violations.append(
                f"内存 {_fmt(snapshot.memory_percent)}% > {_fmt(p['memory_percent'])}%"
            )
        if (
            snapshot.temperature_c is not None
            and snapshot.temperature_c > float(p["temperature_c"])
        ):
            violations.append(
                f"温度 {_fmt(snapshot.temperature_c)}°C > {_fmt(p['temperature_c'])}°C"
            )
        if violations:
            obs["resource_high"][device_key] = Observation(
                entity_key=device_key,
                entity_label=device.name,
                message=f"设备 {device.name} 资源过高：" + "；".join(violations),
                details={
                    "cpu_percent": snapshot.cpu_percent,
                    "memory_percent": snapshot.memory_percent,
                    "temperature_c": snapshot.temperature_c,
                    "violations": violations,
                },
                duration_s=int(p.get("duration_s", 300)),
                params=p,
            )

    if "onu_drop" in rules:
        p = params["onu_drop"]
        window_s = int(p.get("window_s", 300))
        current_online = sum(1 for onu in snapshot.onus if onu.online_state == "online")
        baseline = db.scalar(
            select(MetricPoint.value)
            .where(
                MetricPoint.resolution == "raw",
                MetricPoint.metric == "device.onu_online",
                MetricPoint.entity_id == device_key,
                MetricPoint.ts <= now - timedelta(seconds=window_s),
            )
            .order_by(MetricPoint.ts.desc())
            .limit(1)
        )
        if baseline is not None and baseline >= 1 and current_online < baseline:
            drop = int(baseline - current_online)
            percent = drop / baseline * 100
            if drop >= int(p.get("min_count", 1)) and percent >= float(
                p.get("drop_percent", 20)
            ):
                obs["onu_drop"][device_key] = Observation(
                    entity_key=device_key,
                    entity_label=device.name,
                    message=(
                        f"设备 {device.name} 在线 ONU 数骤降：{int(baseline)} → {current_online}"
                        f"（-{percent:.0f}%，窗口 {window_s} 秒）"
                    ),
                    details={
                        "baseline_online": int(baseline),
                        "current_online": current_online,
                        "drop_count": drop,
                        "drop_percent": round(percent, 1),
                        "window_s": window_s,
                    },
                    params=p,
                )
    return obs


def evaluate_alerts(
    db: Session,
    *,
    device_id: int,
    snapshot: DeviceSnapshot | None,
    error: str | None,
    observed_at: datetime,
    commit: bool = False,
) -> dict[str, int]:
    """Evaluate configured alert rules after a poll. Idempotent per poll."""
    device = db.get(Device, device_id)
    if device is None:
        return {}
    enabled_rules = {rule.rule_type: rule for rule in get_rules(db) if rule.enabled}
    bootstrap = get_setting(db, "alerts_bootstrap_done", "0") != "1"
    observations = _observations(
        db,
        device=device,
        snapshot=snapshot,
        error=error,
        rules=enabled_rules,
        now=observed_at,
    )
    created = 0
    resolved = 0

    for rule_type, entity_obs in observations.items():
        rule = enabled_rules[rule_type]
        all_conditions = list(
            db.scalars(
                select(AlertCondition).where(AlertCondition.rule_type == rule_type)
            ).all()
        )
        conditions = {(c.entity_key): c for c in all_conditions}
        open_alerts = {
            alert.entity_key: alert
            for alert in db.scalars(
                select(Alert)
                .where(
                    Alert.rule_type == rule_type,
                    Alert.status.in_(OPEN_STATUSES),
                )
                .order_by(Alert.id.desc())
            ).all()
        }

        for entity_key, ob in entity_obs.items():
            cond = conditions.get(entity_key)
            if cond is None:
                cond = AlertCondition(
                    rule_type=rule_type,
                    entity_key=entity_key,
                    entity_label=ob.entity_label,
                    first_seen_at=observed_at,
                    last_seen_at=observed_at,
                    streak=1,
                )
                db.add(cond)
                conditions[entity_key] = cond
            else:
                cond.streak += 1
            cond.entity_label = ob.entity_label
            cond.last_seen_at = observed_at
            cond.details_json = json.dumps(ob.details, ensure_ascii=False, default=str)
            cond.updated_at = observed_at

            if bootstrap:
                if ob.duration_s is not None:
                    cond.first_seen_at = observed_at - timedelta(seconds=max(0, ob.duration_s))
                if ob.cycles is not None:
                    cond.streak = max(cond.streak, ob.cycles)

            dedup_key = f"{rule_type}:{entity_key}"
            open_alert = open_alerts.get(entity_key)
            if open_alert is not None:
                open_alert.last_seen_at = observed_at
                open_alert.updated_at = observed_at
                continue

            if ob.cycles is not None:
                due = cond.streak >= ob.cycles
            elif ob.duration_s is not None:
                due = (observed_at - cond.first_seen_at).total_seconds() >= ob.duration_s
            else:
                due = True
            if not due:
                continue

            if open_alert is None:
                latest_resolved = db.scalar(
                    select(Alert)
                    .where(
                        Alert.dedup_key == dedup_key,
                        Alert.status == "resolved",
                        Alert.resolved_at.is_not(None),
                    )
                    .order_by(Alert.resolved_at.desc(), Alert.id.desc())
                    .limit(1)
                )
                if (
                    latest_resolved is not None
                    and latest_resolved.resolved_at is not None
                    and cond.first_seen_at <= latest_resolved.resolved_at
                ):
                    # Admin manually closed while the condition kept persisting.
                    # Stay quiet until it clears; a fresh occurrence will alert again.
                    continue

            alert = Alert(
                rule_type=rule_type,
                dedup_key=dedup_key,
                entity_key=entity_key,
                entity_label=ob.entity_label,
                severity=rule.severity,
                status="active",
                message=ob.message,
                details_json=json.dumps(ob.details, ensure_ascii=False, default=str),
                rule_params_json=json.dumps(ob.params, ensure_ascii=False, default=str),
                first_seen_at=cond.first_seen_at,
                last_seen_at=observed_at,
                created_at=observed_at,
                updated_at=observed_at,
            )
            db.add(alert)
            db.flush()
            open_alerts[entity_key] = alert
            created += 1

        # Any condition that disappeared for an evaluated rule auto-resolves.
        for entity_key, cond in conditions.items():
            if entity_key in entity_obs:
                continue
            alerts = db.scalars(
                select(Alert).where(
                    Alert.rule_type == rule_type,
                    Alert.entity_key == entity_key,
                    Alert.status.in_(OPEN_STATUSES),
                )
            ).all()
            for alert in alerts:
                was_ignored = alert.status == "ignored"
                alert.status = "resolved"
                alert.resolved_at = observed_at
                alert.resolved_by = None
                alert.resolution = "ignored_recovered" if was_ignored else "auto"
                alert.updated_at = observed_at
                db.add(alert)
                resolved += 1
            db.delete(cond)

    if snapshot is not None and bootstrap:
        set_setting(db, "alerts_bootstrap_done", "1", commit=False)
    db.flush()
    if commit:
        db.commit()
    return {"created": created, "resolved": resolved}


def _alert_query(
    db: Session,
    *,
    status: str | None = None,
    rule_type: str | None = None,
    severity: str | None = None,
    q: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
):
    stmt = select(Alert)
    if status:
        if status == "open":
            stmt = stmt.where(Alert.status.in_(OPEN_STATUSES))
        elif status == "history":
            stmt = stmt.where(Alert.status == "resolved")
        elif status in ("active", "acknowledged", "ignored", "resolved"):
            stmt = stmt.where(Alert.status == status)
        else:
            raise AlertActionError("告警状态筛选无效")
    if rule_type:
        stmt = stmt.where(Alert.rule_type == rule_type)
    if severity:
        stmt = stmt.where(Alert.severity == severity)
    if start is not None:
        stmt = stmt.where(Alert.first_seen_at >= start)
    if end is not None:
        stmt = stmt.where(Alert.first_seen_at <= end)
    text = (q or "").strip()
    if text:
        like = f"%{text}%"
        stmt = stmt.where(
            or_(
                Alert.entity_label.ilike(like),
                Alert.message.ilike(like),
                Alert.entity_key.ilike(like),
                Alert.rule_type.ilike(like),
            )
        )
    return stmt


def alert_counts(db: Session) -> dict[str, int]:
    rows = db.execute(select(Alert.status, func.count()).group_by(Alert.status)).all()
    counts = {key: 0 for key in ("active", "acknowledged", "ignored", "resolved")}
    for status, count in rows:
        counts[status] = int(count)
    counts["open"] = counts["active"] + counts["acknowledged"] + counts["ignored"]
    return counts


def list_alerts(
    db: Session,
    *,
    status: str | None = None,
    rule_type: str | None = None,
    severity: str | None = None,
    q: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Alert], int, dict[str, int]]:
    stmt = _alert_query(
        db,
        status=status,
        rule_type=rule_type,
        severity=severity,
        q=q,
        start=start,
        end=end,
    )
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    priority = case(
        (Alert.status == "active", 0),
        (Alert.status == "acknowledged", 1),
        (Alert.status == "ignored", 2),
        else_=3,
    )
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = list(
        db.scalars(
            stmt.order_by(priority, Alert.first_seen_at.desc(), Alert.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return rows, total, alert_counts(db)


def get_alert(db: Session, alert_id: int) -> Alert:
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise AlertActionError("告警不存在")
    return alert


def acknowledge_alert(
    db: Session,
    alert_id: int,
    *,
    user_id: int,
    username: str,
    client_ip: str | None,
) -> Alert:
    alert = get_alert(db, alert_id)
    if alert.status != "active":
        raise AlertActionError("只有“活动”告警可以确认")
    now = utc_now()
    alert.status = "acknowledged"
    alert.acknowledged_at = now
    alert.acknowledged_by = username
    alert.updated_at = now
    record_audit(
        db,
        action="alert.ack",
        result="ok",
        client_ip=client_ip,
        user_id=user_id,
        username=username,
        target=f"alert:{alert.id}",
        params_sanitized=json.dumps({"rule_type": alert.rule_type, "entity": alert.entity_key}),
    )
    db.commit()
    db.refresh(alert)
    return alert


def ignore_alert(
    db: Session,
    alert_id: int,
    *,
    reason: str | None,
    user_id: int,
    username: str,
    client_ip: str | None,
) -> Alert:
    alert = get_alert(db, alert_id)
    if alert.status not in ("active", "acknowledged"):
        raise AlertActionError("只有活动或已确认告警可以忽略")
    clean_reason = (reason or "").strip()
    if len(clean_reason) > 200:
        raise AlertActionError("忽略原因不能超过 200 个字符")
    now = utc_now()
    alert.status = "ignored"
    alert.ignored_at = now
    alert.ignored_by = username
    alert.ignore_reason = clean_reason or None
    alert.updated_at = now
    record_audit(
        db,
        action="alert.ignore",
        result="ok",
        client_ip=client_ip,
        user_id=user_id,
        username=username,
        target=f"alert:{alert.id}",
        params_sanitized=json.dumps(
            {"rule_type": alert.rule_type, "entity": alert.entity_key, "reason": clean_reason},
            ensure_ascii=False,
        ),
    )
    db.commit()
    db.refresh(alert)
    return alert


def resolve_alert(
    db: Session,
    alert_id: int,
    *,
    user_id: int,
    username: str,
    client_ip: str | None,
) -> Alert:
    alert = get_alert(db, alert_id)
    if alert.status not in ("active", "acknowledged"):
        raise AlertActionError("只有活动或已确认告警可以手动关闭")
    now = utc_now()
    alert.status = "resolved"
    alert.resolved_at = now
    alert.resolved_by = username
    alert.resolution = "manual"
    alert.updated_at = now
    record_audit(
        db,
        action="alert.resolve",
        result="ok",
        client_ip=client_ip,
        user_id=user_id,
        username=username,
        target=f"alert:{alert.id}",
        params_sanitized=json.dumps({"rule_type": alert.rule_type, "entity": alert.entity_key}),
    )
    db.commit()
    db.refresh(alert)
    return alert
