from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import AdminAuth, CurrentAuth, DbDep, OperatorAuth, get_client_ip
from app.models import Alert
from app.schemas.alerts import (
    AlertActionRequest,
    AlertCountsOut,
    AlertListOut,
    AlertOut,
    AlertRuleOut,
    AlertRuleOverrideOut,
    AlertRuleOverrideRequest,
    AlertRuleToggleRequest,
    AlertRuleValueUpdateRequest,
)
from app.services import alert_rules, alerts
from app.services.alerts import AlertActionError
from app.services.trends import TrendError, parse_utc

router = APIRouter(prefix="/alerts", tags=["alerts"])


def _alert_out(alert: Alert) -> AlertOut:
    return AlertOut(
        id=alert.id,
        rule_type=alert.rule_type,
        rule_name=alert_rules.RULE_SPECS.get(alert.rule_type, {}).get("name", alert.rule_type),
        dedup_key=alert.dedup_key,
        entity_key=alert.entity_key,
        entity_label=alert.entity_label,
        severity=alert.severity,
        severity_label=alert_rules.SEVERITY_LABELS.get(alert.severity, alert.severity),
        status=alert.status,
        status_label=alerts.STATUS_LABELS.get(alert.status, alert.status),
        message=alert.message,
        details=json.loads(alert.details_json) if alert.details_json else None,
        rule_params=json.loads(alert.rule_params_json) if alert.rule_params_json else None,
        first_seen_at=alert.first_seen_at,
        last_seen_at=alert.last_seen_at,
        resolved_at=alert.resolved_at,
        resolved_by=alert.resolved_by,
        resolution=alert.resolution,
        acknowledged_at=alert.acknowledged_at,
        acknowledged_by=alert.acknowledged_by,
        ignored_at=alert.ignored_at,
        ignored_by=alert.ignored_by,
        ignore_reason=alert.ignore_reason,
        created_at=alert.created_at,
        updated_at=alert.updated_at,
    )


@router.get("", response_model=AlertListOut)
def list_alerts(
    db: DbDep,
    _auth: CurrentAuth,
    status: str | None = None,
    rule_type: str | None = None,
    severity: str | None = None,
    q: str | None = None,
    start: str | None = None,
    end: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> AlertListOut:
    try:
        begin = parse_utc(start) if start else None
        finish = parse_utc(end) if end else None
        rows, total, counts = alerts.list_alerts(
            db,
            status=status,
            rule_type=rule_type,
            severity=severity,
            q=q,
            start=begin,
            end=finish,
            page=page,
            page_size=page_size,
        )
    except (AlertActionError, TrendError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return AlertListOut(
        items=[_alert_out(row) for row in rows],
        total=total,
        page=max(1, page),
        page_size=min(max(1, page_size), 100),
        counts=AlertCountsOut(**counts),
    )


@router.get("/counts", response_model=AlertCountsOut)
def alert_counts(db: DbDep, _auth: CurrentAuth) -> AlertCountsOut:
    return AlertCountsOut(**alerts.alert_counts(db))


@router.get("/rules", response_model=list[AlertRuleOut])
def list_rules(db: DbDep, _auth: CurrentAuth) -> list[AlertRuleOut]:
    return [AlertRuleOut.model_validate(alert_rules.rule_to_dict(rule)) for rule in alert_rules.get_rules(db)]


@router.get("/rules/optical/overrides", response_model=list[AlertRuleOverrideOut])
def list_overrides(db: DbDep, _auth: CurrentAuth) -> list[AlertRuleOverrideOut]:
    return [
        AlertRuleOverrideOut(
            model=row.model,
            params=json.loads(row.params_json),
            updated_at=row.updated_at,
            updated_by=row.updated_by,
        )
        for row in alert_rules.list_optical_overrides(db)
    ]


@router.put("/rules/optical/overrides", response_model=AlertRuleOverrideOut)
def upsert_override(
    payload: AlertRuleOverrideRequest,
    request: Request,
    db: DbDep,
    auth: AdminAuth,
) -> AlertRuleOverrideOut:
    client_ip = get_client_ip(request)
    try:
        row = alert_rules.upsert_optical_override(
            db,
            payload.model,
            payload.values,
            user_id=auth.user.id,
            username=auth.user.username,
            client_ip=client_ip,
        )
    except alert_rules.AlertRuleError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return AlertRuleOverrideOut(
        model=row.model,
        params=json.loads(row.params_json),
        updated_at=row.updated_at,
        updated_by=row.updated_by,
    )


@router.delete("/rules/optical/overrides/{model}", response_model=dict)
def delete_override(
    model: str,
    request: Request,
    db: DbDep,
    auth: AdminAuth,
) -> dict:
    client_ip = get_client_ip(request)
    try:
        alert_rules.delete_optical_override(
            db,
            model,
            user_id=auth.user.id,
            username=auth.user.username,
            client_ip=client_ip,
        )
    except alert_rules.AlertRuleError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return {"ok": True}


@router.patch("/rules/{rule_type}/values/{key}", response_model=AlertRuleOut)
def update_rule_value(
    rule_type: str,
    key: str,
    payload: AlertRuleValueUpdateRequest,
    request: Request,
    db: DbDep,
    auth: AdminAuth,
) -> AlertRuleOut:
    client_ip = get_client_ip(request)
    try:
        rule = alert_rules.update_rule_value(
            db,
            rule_type,
            key,
            payload.value,
            user_id=auth.user.id,
            username=auth.user.username,
            client_ip=client_ip,
        )
    except alert_rules.AlertRuleError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return AlertRuleOut.model_validate(alert_rules.rule_to_dict(rule))


@router.patch("/rules/{rule_type}/enabled", response_model=AlertRuleOut)
def toggle_rule(
    rule_type: str,
    payload: AlertRuleToggleRequest,
    request: Request,
    db: DbDep,
    auth: AdminAuth,
) -> AlertRuleOut:
    client_ip = get_client_ip(request)
    try:
        rule = alert_rules.set_rule_enabled(
            db,
            rule_type,
            payload.enabled,
            user_id=auth.user.id,
            username=auth.user.username,
            client_ip=client_ip,
        )
    except alert_rules.AlertRuleError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return AlertRuleOut.model_validate(alert_rules.rule_to_dict(rule))


@router.post("/{alert_id}/ack", response_model=AlertOut)
def ack_alert(
    alert_id: int,
    request: Request,
    db: DbDep,
    auth: OperatorAuth,
) -> AlertOut:
    client_ip = get_client_ip(request)
    try:
        row = alerts.acknowledge_alert(
            db, alert_id, user_id=auth.user.id, username=auth.user.username, client_ip=client_ip
        )
    except AlertActionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return _alert_out(row)


@router.post("/{alert_id}/ignore", response_model=AlertOut)
def ignore_alert(
    alert_id: int,
    payload: AlertActionRequest,
    request: Request,
    db: DbDep,
    auth: OperatorAuth,
) -> AlertOut:
    client_ip = get_client_ip(request)
    try:
        row = alerts.ignore_alert(
            db,
            alert_id,
            reason=payload.reason,
            user_id=auth.user.id,
            username=auth.user.username,
            client_ip=client_ip,
        )
    except AlertActionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return _alert_out(row)


@router.post("/{alert_id}/resolve", response_model=AlertOut)
def resolve_alert(
    alert_id: int,
    request: Request,
    db: DbDep,
    auth: OperatorAuth,
) -> AlertOut:
    client_ip = get_client_ip(request)
    try:
        row = alerts.resolve_alert(
            db, alert_id, user_id=auth.user.id, username=auth.user.username, client_ip=client_ip
        )
    except AlertActionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return _alert_out(row)
