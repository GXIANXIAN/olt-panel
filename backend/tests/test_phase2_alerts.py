from __future__ import annotations

from conftest import login
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.timeutils import utc_now
from app.models import AuditLog, Device
from app.poller.mock import MockSource
from app.services.polling import _apply_snapshot_or_error


def _csrf(client) -> str:
    return client.get("/api/v1/auth/me").json()["csrf_token"]


def _apply_modified(mutate) -> None:
    with SessionLocal() as db:
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        assert device is not None
        device_id = device.id
    now = utc_now()
    snapshot = MockSource().collect(now)
    if mutate:
        mutate(snapshot)
    _apply_snapshot_or_error(device_id, snapshot, None, 42, now)


def test_alerts_bootstrap_lifecycle(admin_client):
    csrf = _csrf(admin_client)
    initial = admin_client.get("/api/v1/alerts?status=open").json()
    # mock fixture: 1 offline board, 1 down PON, 3 offline ONUs => 5 immediate alerts
    assert initial["total"] == 5
    assert initial["counts"]["active"] == 5
    rules = {row["rule_type"]: row for row in initial["items"]}
    assert set(rules) == {"board_abnormal", "pon_down", "onu_offline"}

    board_alert = rules["board_abnormal"]
    ack = admin_client.post(
        f"/api/v1/alerts/{board_alert['id']}/ack", headers={"X-CSRF-Token": csrf}
    )
    assert ack.status_code == 200
    assert ack.json()["status"] == "acknowledged"
    assert ack.json()["acknowledged_by"] == "admin"

    ignore = admin_client.post(
        f"/api/v1/alerts/{rules['pon_down']['id']}/ignore",
        json={"reason": "计划内 PON 割接"},
        headers={"X-CSRF-Token": csrf},
    )
    assert ignore.status_code == 200
    assert ignore.json()["status"] == "ignored"
    assert ignore.json()["ignore_reason"] == "计划内 PON 割接"

    # Manual close of an ONU offline alert while it still persists must stay quiet.
    onu_alert = rules["onu_offline"]
    resolved = admin_client.post(
        f"/api/v1/alerts/{onu_alert['id']}/resolve",
        headers={"X-CSRF-Token": csrf},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["resolution"] == "manual"

    _apply_modified(None)
    after_first = admin_client.get("/api/v1/alerts?status=open").json()
    # board acknowledged + PON ignored + two other ONU offline alerts
    assert after_first["total"] == 4

    # Closing an ignored alert is not allowed; it auto-resolves only when the
    # underlying PON condition clears.
    bad = admin_client.post(
        f"/api/v1/alerts/{ignore.json()['id']}/resolve",
        headers={"X-CSRF-Token": csrf},
    )
    assert bad.status_code == 409

    def bring_ignored_onu_online(snapshot):
        # Resolve the ignored PON alert by bringing the down PON up.
        for port in snapshot.ports:
            if port.port_no == 6:
                port.oper_status = "up"

    _apply_modified(bring_ignored_onu_online)
    history = admin_client.get("/api/v1/alerts?status=history").json()
    ignored_resolved = next(
        row for row in history["items"] if row["id"] == ignore.json()["id"]
    )
    assert ignored_resolved["status"] == "resolved"
    assert ignored_resolved["resolution"] == "ignored_recovered"

    # A fresh occurrence of the ignored condition creates a new alert.
    _apply_modified(None)
    opened_again = admin_client.get(
        "/api/v1/alerts?status=open&rule_type=pon_down"
    ).json()
    assert opened_again["total"] == 1

    with SessionLocal() as db:
        actions = {
            row.action
            for row in db.scalars(select(AuditLog).where(AuditLog.action.like("alert.%"))).all()
        }
    assert {"alert.ack", "alert.ignore", "alert.resolve"} <= actions


def test_poll_failure_keeps_entity_alerts_and_conditions(admin_client):
    with SessionLocal() as db:
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        assert device is not None
        device_id = device.id
    before = admin_client.get("/api/v1/alerts?status=open").json()
    assert before["total"] == 5
    # One transient SNMP timeout must NOT resolve PON/board/ONU alerts.
    _apply_snapshot_or_error(
        device_id,
        None,
        "SnmpPollError: SNMP GET 失败: No SNMP response received before timeout",
        4000,
        utc_now(),
    )
    after_error = admin_client.get("/api/v1/alerts?status=open").json()
    assert after_error["total"] == 5
    assert after_error["counts"]["resolved"] == 0
    # A following successful poll must keep the same alert ids (no churn).
    _apply_modified(None)
    after_recovery = admin_client.get("/api/v1/alerts?status=open").json()
    assert after_recovery["total"] == 5
    assert {row["id"] for row in after_recovery["items"]} == {
        row["id"] for row in before["items"]
    }


def test_alert_rule_values_are_individually_editable(admin_client):
    csrf = _csrf(admin_client)
    rules = admin_client.get("/api/v1/alerts/rules").json()
    offline = next(row for row in rules if row["rule_type"] == "onu_offline")
    assert offline["values"][0]["key"] == "duration_s"
    assert offline["values"][0]["value"] == 60

    updated = admin_client.patch(
        "/api/v1/alerts/rules/onu_offline/values/duration_s",
        json={"value": 30},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["values"][0]["value"] == 30

    severity = admin_client.patch(
        "/api/v1/alerts/rules/onu_offline/values/severity",
        json={"value": "critical"},
        headers={"X-CSRF-Token": csrf},
    )
    assert severity.status_code == 200
    assert severity.json()["severity"] == "critical"

    bad_low = admin_client.patch(
        "/api/v1/alerts/rules/optical/values/rx_low_dbm",
        json={"value": -5},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_low.status_code == 422
    assert "低限" in bad_low.json()["message"]

    bad_type = admin_client.patch(
        "/api/v1/alerts/rules/onu_drop/values/min_count",
        json={"value": 0},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_type.status_code == 422

    toggled = admin_client.patch(
        "/api/v1/alerts/rules/pon_down/enabled",
        json={"enabled": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert toggled.status_code == 200
    assert toggled.json()["enabled"] is False

    override = admin_client.put(
        "/api/v1/alerts/rules/optical/overrides",
        json={"model": "ONT-DEMO-1", "values": {"rx_low_dbm": -25, "cycles": 3}},
        headers={"X-CSRF-Token": csrf},
    )
    assert override.status_code == 200, override.text
    assert override.json()["params"]["rx_low_dbm"] == -25
    overrides = admin_client.get("/api/v1/alerts/rules/optical/overrides").json()
    assert any(row["model"] == "ONT-DEMO-1" for row in overrides)


def test_alert_rule_requires_admin_and_csrf(client):
    login(client)
    csrf = _csrf(client)
    no_csrf = client.patch(
        "/api/v1/alerts/rules/onu_offline/values/duration_s", json={"value": 10}
    )
    assert no_csrf.status_code == 403
    bad_value = client.patch(
        "/api/v1/alerts/rules/onu_offline/values/duration_s",
        json={"value": "abc"},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_value.status_code == 422
