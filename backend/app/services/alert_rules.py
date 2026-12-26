from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.timeutils import utc_now
from app.models import AlertRule, AlertRuleOverride
from app.services.auth import record_audit

SEVERITY_LABELS = {"info": "提示", "warning": "警告", "critical": "严重"}
SEVERITY_OPTIONS = ["info", "warning", "critical"]


class AlertRuleError(ValueError):
    """User-facing rule validation error."""


def _p(
    key: str,
    label: str,
    default: int | float,
    *,
    value_type: str = "int",
    unit: str = "",
    minimum: float | None = None,
    maximum: float | None = None,
    step: float = 1,
    description: str = "",
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "default": default,
        "value_type": value_type,
        "unit": unit,
        "min": minimum,
        "max": maximum,
        "step": step,
        "description": description,
    }


RULE_SPECS: dict[str, dict[str, Any]] = {
    "device_unreachable": {
        "name": "设备不可达",
        "description": "连续轮询失败达到次数后触发，设备级去重。",
        "default_severity": "critical",
        "params": [
            _p("failures", "连续失败次数", 3, unit="次", minimum=1, maximum=100),
        ],
    },
    "data_stale": {
        "name": "数据过期 / 轮询卡住",
        "description": "距最近一次成功轮询超过多个周期后触发。",
        "default_severity": "warning",
        "params": [
            _p("cycles", "超过周期数", 3, unit="个周期", minimum=1, maximum=100),
        ],
    },
    "board_abnormal": {
        "name": "单板异常 / 离线",
        "description": "在架单板状态不是“正常”持续达到周期数后触发。",
        "default_severity": "critical",
        "params": [
            _p("cycles", "持续周期数", 1, unit="个周期", minimum=1, maximum=100),
        ],
    },
    "pon_down": {
        "name": "PON 口 Down",
        "description": "PON 端口链路状态为 Down 持续达到周期数后触发。",
        "default_severity": "warning",
        "params": [
            _p("cycles", "持续周期数", 1, unit="个周期", minimum=1, maximum=100),
        ],
    },
    "onu_offline": {
        "name": "ONU 掉线",
        "description": "ONU 处于离线状态达到持续时长后触发。",
        "default_severity": "warning",
        "params": [
            _p("duration_s", "持续时长", 60, unit="秒", minimum=0, maximum=86400),
        ],
    },
    "optical": {
        "name": "ONU 光功率越限",
        "description": "ONU 收光/发光或 OLT 收光越限持续达到周期数后触发；可按 ONU 型号覆盖。",
        "default_severity": "warning",
        "params": [
            _p("rx_low_dbm", "ONU Rx 低限", -27, value_type="float", unit="dBm", minimum=-60, maximum=0, step=0.1),
            _p("rx_high_dbm", "ONU Rx 高限", -8, value_type="float", unit="dBm", minimum=-60, maximum=20, step=0.1),
            _p("olt_rx_low_dbm", "OLT Rx 低限", -30, value_type="float", unit="dBm", minimum=-60, maximum=0, step=0.1),
            _p("tx_low_dbm", "ONU Tx 低限", -2, value_type="float", unit="dBm", minimum=-30, maximum=20, step=0.1),
            _p("tx_high_dbm", "ONU Tx 高限", 7, value_type="float", unit="dBm", minimum=-30, maximum=30, step=0.1),
            _p("cycles", "持续周期数", 2, unit="个周期", minimum=1, maximum=100),
        ],
    },
    "resource_high": {
        "name": "CPU / 内存 / 温度过高",
        "description": "设备资源超过阈值持续达到时长后触发；不可用的指标不会触发。",
        "default_severity": "warning",
        "params": [
            _p("cpu_percent", "CPU 使用率阈值", 80, value_type="float", unit="%", minimum=1, maximum=100, step=1),
            _p("memory_percent", "内存使用率阈值", 85, value_type="float", unit="%", minimum=1, maximum=100, step=1),
            _p("temperature_c", "温度阈值", 65, value_type="float", unit="°C", minimum=1, maximum=120, step=1),
            _p("duration_s", "持续时长", 300, unit="秒", minimum=0, maximum=86400),
        ],
    },
    "onu_drop": {
        "name": "在线 ONU 数骤降",
        "description": "在窗口时间内在线 ONU 数相对窗口前基线下降达到比例且不少于台数时触发。",
        "default_severity": "warning",
        "params": [
            _p("window_s", "观察窗口", 300, unit="秒", minimum=60, maximum=86400),
            _p("drop_percent", "下降比例阈值", 20, value_type="float", unit="%", minimum=1, maximum=100, step=1),
            _p("min_count", "至少减少台数", 1, unit="台", minimum=1, maximum=10000),
        ],
    },
}

OPTICAL_OVERRIDE_KEYS = (
    "rx_low_dbm",
    "rx_high_dbm",
    "olt_rx_low_dbm",
    "tx_low_dbm",
    "tx_high_dbm",
    "cycles",
)


def _param_defs(rule_type: str) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for item in RULE_SPECS[rule_type]["params"]}


def default_params(rule_type: str) -> dict[str, Any]:
    return {item["key"]: item["default"] for item in RULE_SPECS[rule_type]["params"]}


def _parse_params(raw: str | None, rule_type: str) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    if raw:
        try:
            value = json.loads(raw)
            if isinstance(value, dict):
                parsed = value
        except (TypeError, ValueError):
            parsed = {}
    return {**default_params(rule_type), **parsed}


def _cast_value(definition: dict[str, Any], value: Any) -> int | float:
    if isinstance(value, bool):
        raise AlertRuleError("参数必须是数字")
    try:
        number: int | float = int(value) if definition["value_type"] == "int" else float(value)
    except (TypeError, ValueError):
        raise AlertRuleError(f"{definition['label']} 必须是数字") from None
    if definition["value_type"] == "float" and not isinstance(number, float):
        number = float(number)
    if definition["min"] is not None and number < definition["min"]:
        raise AlertRuleError(f"{definition['label']} 不能小于 {definition['min']}{definition['unit']}")
    if definition["max"] is not None and number > definition["max"]:
        raise AlertRuleError(f"{definition['label']} 不能大于 {definition['max']}{definition['unit']}")
    if definition["value_type"] == "int" and isinstance(number, float) and number != int(number):
        raise AlertRuleError(f"{definition['label']} 必须是整数")
    return number


def _validate_cross_fields(rule_type: str, params: dict[str, Any]) -> None:
    if rule_type == "optical":
        if params["rx_low_dbm"] >= params["rx_high_dbm"]:
            raise AlertRuleError("ONU Rx 低限必须小于高限")
        if params["tx_low_dbm"] >= params["tx_high_dbm"]:
            raise AlertRuleError("ONU Tx 低限必须小于高限")


def seed_alert_rules(db: Session) -> None:
    existing = {row.rule_type for row in db.scalars(select(AlertRule)).all()}
    changed = False
    for rule_type, spec in RULE_SPECS.items():
        if rule_type in existing:
            continue
        db.add(
            AlertRule(
                rule_type=rule_type,
                name=spec["name"],
                enabled=True,
                severity=spec["default_severity"],
                params_json=json.dumps(default_params(rule_type), ensure_ascii=False),
            )
        )
        changed = True
    if changed:
        db.commit()


def get_rule(db: Session, rule_type: str) -> AlertRule:
    rule = db.get(AlertRule, rule_type)
    if rule is None:
        raise AlertRuleError("告警规则不存在")
    return rule


def get_rules(db: Session) -> list[AlertRule]:
    orders = list(RULE_SPECS)
    rules = {row.rule_type: row for row in db.scalars(select(AlertRule)).all()}
    return [rules[rule_type] for rule_type in orders if rule_type in rules]


def rule_to_dict(rule: AlertRule) -> dict[str, Any]:
    spec = RULE_SPECS.get(rule.rule_type, {"name": rule.name, "description": "", "params": []})
    params = _parse_params(rule.params_json, rule.rule_type)
    values = []
    for definition in spec["params"]:
        values.append(
            {
                **definition,
                "value": params.get(definition["key"], definition["default"]),
            }
        )
    return {
        "rule_type": rule.rule_type,
        "name": rule.name,
        "description": spec.get("description", ""),
        "enabled": rule.enabled,
        "severity": rule.severity,
        "severity_label": SEVERITY_LABELS.get(rule.severity, rule.severity),
        "values": values,
        "severity_options": [
            {"value": key, "label": SEVERITY_LABELS[key]} for key in SEVERITY_OPTIONS
        ],
        "updated_at": rule.updated_at,
        "updated_by": rule.updated_by,
    }


def update_rule_value(
    db: Session,
    rule_type: str,
    key: str,
    value: Any,
    *,
    user_id: int,
    username: str,
    client_ip: str | None,
) -> AlertRule:
    rule = get_rule(db, rule_type)
    if key == "severity":
        if value not in SEVERITY_OPTIONS:
            raise AlertRuleError("告警级别无效")
        old: Any = rule.severity
        rule.severity = str(value)
    else:
        definitions = _param_defs(rule_type)
        if key not in definitions:
            raise AlertRuleError("该告警参数不存在")
        definition = definitions[key]
        old = _parse_params(rule.params_json, rule_type).get(key)
        new_value = _cast_value(definition, value)
        params = _parse_params(rule.params_json, rule_type)
        params[key] = new_value
        _validate_cross_fields(rule_type, params)
        rule.params_json = json.dumps(params, ensure_ascii=False)
        value = new_value
    rule.updated_by = username
    rule.updated_at = utc_now()
    db.add(rule)
    record_audit(
        db,
        action="alert.rule.update",
        result="ok",
        client_ip=client_ip,
        user_id=user_id,
        username=username,
        target=f"{rule_type}.{key}",
        params_sanitized=json.dumps({"old": old, "new": value}, ensure_ascii=False),
    )
    db.commit()
    db.refresh(rule)
    return rule


def set_rule_enabled(
    db: Session,
    rule_type: str,
    enabled: bool,
    *,
    user_id: int,
    username: str,
    client_ip: str | None,
) -> AlertRule:
    rule = get_rule(db, rule_type)
    old = rule.enabled
    rule.enabled = enabled
    rule.updated_by = username
    rule.updated_at = utc_now()
    db.add(rule)
    record_audit(
        db,
        action="alert.rule.toggle",
        result="ok",
        client_ip=client_ip,
        user_id=user_id,
        username=username,
        target=rule_type,
        params_sanitized=json.dumps({"old": old, "new": enabled}),
    )
    db.commit()
    db.refresh(rule)
    return rule


def list_optical_overrides(db: Session) -> list[AlertRuleOverride]:
    return list(
        db.scalars(
            select(AlertRuleOverride)
            .where(AlertRuleOverride.rule_type == "optical")
            .order_by(AlertRuleOverride.model)
        ).all()
    )


def effective_optical_params(db: Session, model: str | None) -> dict[str, Any]:
    params = default_params("optical")
    rule = db.get(AlertRule, "optical")
    if rule is not None:
        params.update(_parse_params(rule.params_json, "optical"))
    if model:
        override = db.scalar(
            select(AlertRuleOverride).where(
                AlertRuleOverride.rule_type == "optical",
                AlertRuleOverride.model == model,
            )
        )
        if override is not None:
            params.update(_parse_params(override.params_json, "optical"))
    return params


def upsert_optical_override(
    db: Session,
    model: str,
    values: dict[str, Any],
    *,
    user_id: int,
    username: str,
    client_ip: str | None,
) -> AlertRuleOverride:
    model = model.strip()
    if not model or len(model) > 64:
        raise AlertRuleError("ONU 型号需为 1–64 个字符")
    definitions = _param_defs("optical")
    if not values:
        raise AlertRuleError("至少填写一个覆盖值")
    unknown = set(values) - set(definitions)
    if unknown:
        raise AlertRuleError(f"不支持的覆盖参数：{', '.join(sorted(unknown))}")
    merged = effective_optical_params(db, None)
    for key, raw in values.items():
        merged[key] = _cast_value(definitions[key], raw)
    _validate_cross_fields("optical", merged)
    override = db.scalar(
        select(AlertRuleOverride).where(
            AlertRuleOverride.rule_type == "optical",
            AlertRuleOverride.model == model,
        )
    )
    if override is None:
        override = AlertRuleOverride(rule_type="optical", model=model)
        db.add(override)
    override.params_json = json.dumps(
        {key: merged[key] for key in values}, ensure_ascii=False
    )
    override.updated_by = username
    override.updated_at = utc_now()
    record_audit(
        db,
        action="alert.rule.override",
        result="ok",
        client_ip=client_ip,
        user_id=user_id,
        username=username,
        target=f"optical.{model}",
        params_sanitized=json.dumps(values, ensure_ascii=False),
    )
    db.commit()
    db.refresh(override)
    return override


def delete_optical_override(
    db: Session,
    model: str,
    *,
    user_id: int,
    username: str,
    client_ip: str | None,
) -> None:
    override = db.scalar(
        select(AlertRuleOverride).where(
            AlertRuleOverride.rule_type == "optical",
            AlertRuleOverride.model == model,
        )
    )
    if override is None:
        raise AlertRuleError("型号覆盖不存在")
    db.delete(override)
    record_audit(
        db,
        action="alert.rule.override_delete",
        result="ok",
        client_ip=client_ip,
        user_id=user_id,
        username=username,
        target=f"optical.{model}",
    )
    db.commit()
