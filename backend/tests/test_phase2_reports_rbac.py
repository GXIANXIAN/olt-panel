from __future__ import annotations

from datetime import timedelta
from io import BytesIO

from conftest import TEST_DATA_DIR, TEST_PASSWORD, login
from openpyxl import load_workbook
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.timeutils import utc_now
from app.models import (
    Alert,
    AuditLog,
    BackupRecord,
    InAppNotification,
    MetricPoint,
    Onu,
    ReportExport,
    Setting,
)
from app.services.metrics import rollup_metrics
from app.services.retention import apply_retention
from app.services.scheduler import run_daily_jobs


def _csrf(client) -> str:
    return client.get("/api/v1/auth/me").json()["csrf_token"]


def _login_csrf(client, username: str, password: str) -> str:
    response = login(client, username=username, password=password)
    return response.json()["csrf_token"]


def test_metrics_rollup_and_trends(admin_client):
    with SessionLocal() as db:
        raw = db.scalars(select(MetricPoint).where(MetricPoint.resolution == "raw")).all()
        assert len(raw) > 10
        metrics = {row.metric for row in raw}
        assert {"device.cpu_percent", "device.memory_percent", "device.temperature_c"} <= metrics
        assert "port.online_onus" in metrics
        assert "onu.rx_dbm" in metrics
        now = utc_now()
        counts = rollup_metrics(db, now=now + timedelta(minutes=2), minutes_back=5, hours_back=0)
        assert counts["1m"] > 0
        agg = db.scalars(
            select(MetricPoint).where(MetricPoint.resolution == "1m")
        ).first()
        assert agg is not None
        assert agg.min_value is not None and agg.max_value is not None

    raw_trends = admin_client.get("/api/v1/trends?range=1h")
    assert raw_trends.status_code == 200, raw_trends.text
    raw_body = raw_trends.json()
    assert raw_body["resolution"] == "raw"
    keys = {row["key"] for row in raw_body["series"]}
    assert "device:device.cpu_percent" in keys
    assert any(key.startswith("onu:") and key.endswith(":rx_dbm") for key in keys)
    assert len(raw_body["onus"]) == 28

    agg_trends = admin_client.get("/api/v1/trends?range=24h")
    assert agg_trends.status_code == 200
    assert agg_trends.json()["resolution"] == "1m"
    assert len(agg_trends.json()["series"]) > 0

    custom = admin_client.get(
        "/api/v1/trends?range=custom&start=2026-12-25T00:00:00Z&end=2026-12-25T01:00:00Z"
    )
    assert custom.status_code == 200
    bad = admin_client.get("/api/v1/trends?range=99d")
    assert bad.status_code == 422


def test_reports_generation_download_and_backup(admin_client):
    csrf = _csrf(admin_client)
    generated = {}
    for report_type in ("online", "optical", "offline", "alerts", "daily"):
        response = admin_client.post(
            "/api/v1/reports/generate",
            json={"report_type": report_type},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200, response.text
        generated[report_type] = response.json()
        assert response.json()["file_name"].endswith(".xlsx")
        assert response.json()["file_size"] > 1000

    daily = generated["daily"]
    download = admin_client.get(f"/api/v1/reports/{daily['id']}/download")
    assert download.status_code == 200
    wb = load_workbook(BytesIO(download.content))
    assert wb.sheetnames == ["概览", "ONU在线率", "光功率", "离线ONU", "告警汇总"]
    online_wb = load_workbook(
        BytesIO(admin_client.get(f"/api/v1/reports/{generated['online']['id']}/download").content)
    )
    assert "ONU在线率" in online_wb.sheetnames

    listed = admin_client.get("/api/v1/reports")
    assert listed.status_code == 200
    assert len(listed.json()) >= 5
    assert any(TEST_DATA_DIR.joinpath("exports").glob("*.xlsx"))

    backup = admin_client.post("/api/v1/backups", headers={"X-CSRF-Token": csrf})
    assert backup.status_code == 200, backup.text
    assert backup.json()["kind"] == "manual"
    backup_file = TEST_DATA_DIR / "backups" / backup.json()["file_name"]
    assert backup_file.is_file() and backup_file.stat().st_size > 1000
    backups = admin_client.get("/api/v1/backups").json()
    assert backups[0]["file_name"] == backup.json()["file_name"]


def test_rbac_and_users_audit(client):
    login(client)
    admin_csrf = _csrf(client)
    admin_id = client.get("/api/v1/auth/me").json()["user"]["id"]
    for username, role, password in (
        ("operator1", "operator", "OperatorPass#2026"),
        ("viewer1", "viewer", "ViewerPass#2026"),
    ):
        created = client.post(
            "/api/v1/users",
            json={"username": username, "password": password, "role": role},
            headers={"X-CSRF-Token": admin_csrf},
        )
        assert created.status_code == 200, created.text
        assert created.json()["role"] == role

    users = client.get("/api/v1/users").json()
    assert {row["username"] for row in users} == {"admin", "operator1", "viewer1"}
    weak = client.post(
        "/api/v1/users",
        json={"username": "weak1", "password": "short", "role": "viewer"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert weak.status_code == 422
    self_disable = client.patch(
        f"/api/v1/users/{admin_id}",
        json={"disabled": True},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert self_disable.status_code == 422

    # Operator: may ack / export reports, may not edit rules or manage users.
    op_csrf = _login_csrf(client, "operator1", "OperatorPass#2026")
    active = client.get("/api/v1/alerts?status=active").json()["items"]
    assert active
    ack = client.post(
        f"/api/v1/alerts/{active[0]['id']}/ack", headers={"X-CSRF-Token": op_csrf}
    )
    assert ack.status_code == 200
    op_report = client.post(
        "/api/v1/reports/generate",
        json={"report_type": "offline"},
        headers={"X-CSRF-Token": op_csrf},
    )
    assert op_report.status_code == 200
    op_rule = client.patch(
        "/api/v1/alerts/rules/onu_offline/values/duration_s",
        json={"value": 10},
        headers={"X-CSRF-Token": op_csrf},
    )
    assert op_rule.status_code == 403
    assert client.get("/api/v1/users").status_code == 403

    # Viewer: read-only; no alert actions, no report generation, no users.
    view_csrf = _login_csrf(client, "viewer1", "ViewerPass#2026")
    assert client.get("/api/v1/trends?range=1h").status_code == 200
    assert client.get("/api/v1/alerts").status_code == 200
    assert (
        client.post(
            f"/api/v1/alerts/{active[1]['id']}/ack", headers={"X-CSRF-Token": view_csrf}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/reports/generate",
            json={"report_type": "online"},
            headers={"X-CSRF-Token": view_csrf},
        ).status_code
        == 403
    )
    assert client.get("/api/v1/users").status_code == 403

    # Back to admin: audit filters and CSV export work.
    admin_csrf = _login_csrf(client, "admin", TEST_PASSWORD)
    audit = client.get("/api/v1/audit?action=user.create")
    assert audit.status_code == 200
    assert audit.json()["total"] >= 2
    assert "user.create" in audit.json()["actions"]
    csv_response = client.get("/api/v1/audit/export.csv?action=user.create")
    assert csv_response.status_code == 200
    assert "text/csv" in csv_response.headers["content-type"]
    assert "operator1" in csv_response.text
    assert "user.create" in csv_response.text
    after_export = client.get("/api/v1/audit?action=audit.export").json()
    assert after_export["total"] >= 1


def test_scheduler_daily_jobs_idempotent():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    with SessionLocal() as db:
        local_now = datetime(2026, 12, 25, 8, 5, tzinfo=ZoneInfo("Asia/Shanghai"))
        now = local_now.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
        first = run_daily_jobs(db, now=now, local_now=local_now)
        assert first.get("backup") == "ok"
        assert "daily_report" in first
        second = run_daily_jobs(db, now=now, local_now=local_now)
        assert second == {}
        assert db.get(Setting, "daily_backup_last_date").value == "2026-12-25"
        assert db.get(Setting, "daily_report_last_date").value == "2026-12-25"
        assert db.scalar(select(BackupRecord)) is not None
        assert db.scalar(select(ReportExport).where(ReportExport.report_type == "daily")) is not None


def test_retention_removes_expired_but_keeps_open_alerts():
    now = utc_now()
    with SessionLocal() as db:
        db.add_all(
            [
                MetricPoint(
                    resolution="raw",
                    ts=now - timedelta(days=8),
                    metric="device.cpu_percent",
                    entity_id="device:1",
                    value=1.0,
                ),
                MetricPoint(
                    resolution="raw",
                    ts=now - timedelta(days=15),
                    metric="onu.rx_dbm",
                    entity_id="onu:OLD",
                    value=-20.0,
                ),
                MetricPoint(
                    resolution="1m",
                    ts=now - timedelta(days=31),
                    metric="device.cpu_percent",
                    entity_id="device:1",
                    value=1.0,
                ),
                MetricPoint(
                    resolution="1h",
                    ts=now - timedelta(days=366),
                    metric="device.cpu_percent",
                    entity_id="device:1",
                    value=1.0,
                ),
                Alert(
                    rule_type="pon_down",
                    dedup_key="pon_down:old",
                    entity_key="pon:old",
                    entity_label="old",
                    severity="warning",
                    status="resolved",
                    message="old",
                    first_seen_at=now - timedelta(days=400),
                    last_seen_at=now - timedelta(days=400),
                    resolved_at=now - timedelta(days=400),
                    resolution="auto",
                    created_at=now - timedelta(days=400),
                    updated_at=now - timedelta(days=400),
                ),
                Alert(
                    rule_type="pon_down",
                    dedup_key="pon_down:still-active",
                    entity_key="pon:still-active",
                    entity_label="active",
                    severity="warning",
                    status="active",
                    message="active",
                    first_seen_at=now - timedelta(days=400),
                    last_seen_at=now,
                    created_at=now - timedelta(days=400),
                    updated_at=now,
                ),
                AuditLog(
                    ts=now - timedelta(days=181),
                    username="old",
                    action="login",
                    result="ok",
                ),
                InAppNotification(
                    category="system",
                    title="old",
                    message="old",
                    created_at=now - timedelta(days=91),
                ),
            ]
        )
        db.commit()
        counts = apply_retention(db, now=now)
        assert counts["metric_points"] == 4
        assert counts["alerts"] == 1
        assert counts["audit_logs"] >= 1
        assert counts["in_app_notifications"] >= 1
        remaining_alerts = db.scalars(select(Alert)).all()
        assert any(a.dedup_key == "pon_down:still-active" for a in remaining_alerts)
        assert all(a.dedup_key != "pon_down:old" for a in remaining_alerts)


def test_report_neutralizes_formula_like_onu_description(admin_client):
    with SessionLocal() as db:
        onu = db.scalars(select(Onu).where(Onu.online_state == "offline")).first()
        assert onu is not None
        onu.description = "=1+1"
        db.commit()
    csrf = _csrf(admin_client)
    response = admin_client.post(
        "/api/v1/reports/generate",
        json={"report_type": "offline"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    download = admin_client.get(f"/api/v1/reports/{response.json()['id']}/download")
    wb = load_workbook(BytesIO(download.content))
    values = [cell.value for row in wb["离线ONU"].iter_rows() for cell in row]
    assert "'=1+1" in values
    assert "=1+1" not in values
