from __future__ import annotations

import json
import time
import uuid

from conftest import TEST_PASSWORD, login
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.timeutils import utc_now
from app.models import AuditLog, Onu, OnuOperation
from app.poller.snmp_write import SnmpWriteError, SnmpWriteTimeout
from app.services import onu_writes

RW_COMMUNITY = "Stage3TestCommunityXyz9876"
OPERATOR_PASSWORD = "OperatorPass#2026"
VIEWER_PASSWORD = "ViewerPass#2026"


def _csrf(client) -> str:
    return client.get("/api/v1/auth/me").json()["csrf_token"]


def _configure_rw() -> None:
    with SessionLocal() as db:
        onu_writes.set_rw_community(db, RW_COMMUNITY)


def _first_onu() -> Onu:
    with SessionLocal() as db:
        onu = db.scalars(select(Onu).order_by(Onu.id)).first()
    assert onu is not None
    return onu


def _create_user(client, admin_csrf: str, username: str, role: str, password: str) -> None:
    response = client.post(
        "/api/v1/users",
        json={"username": username, "password": password, "role": role},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert response.status_code == 200, response.text


def _wait_op(client, op_id: int, timeout: float = 12.0) -> dict:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        data = client.get(f"/api/v1/onu-operations/{op_id}").json()
        if data["status"] in ("success", "failed", "unknown"):
            return data
        time.sleep(0.1)
    raise AssertionError(f"operation {op_id} did not finish within {timeout}s")


def _start(client, csrf: str, onu_id: int, operation: str, *, params=None, confirmed=True,
           confirm_text="", password=None) -> dict:
    payload = {
        "operation": operation,
        "params": params or {},
        "confirmed": confirmed,
        "confirm_text": confirm_text,
        "password": password,
        "idempotency_key": uuid.uuid4().hex,
    }
    response = client.post(
        f"/api/v1/onus/{onu_id}/operations",
        json=payload,
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _make_pending(operation: str, params: dict, onu: Onu) -> int:
    with SessionLocal() as db:
        row = OnuOperation(
            device_id=onu.device_id,
            onu_id=onu.id,
            onu_sn=onu.sn,
            onu_description=onu.description,
            operation=operation,
            params_json=json.dumps(params, ensure_ascii=False),
            status="pending",
            requested_by="admin",
            idempotency_key=uuid.uuid4().hex,
            requested_at=utc_now(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


class _ReadbackWriter:
    """Fake writer: initial values plus optional behaviours for timeout tests."""

    def __init__(self, *, description: str = "old", fail_reset: bool = False) -> None:
        self.description = description
        self.status = 1
        self.active = 1
        self.calls = 0
        self.fail_reset = fail_reset

    def get_run_status(self):
        return self.status

    def get_description(self):
        return self.description

    def get_active(self):
        return self.active

    def get_entry_status(self):
        return 1

    def set_description(self, value: str):
        self.calls += 1
        self.description = value

    def reset(self):
        self.calls += 1
        if self.fail_reset:
            raise SnmpWriteTimeout("simulated SET timeout")
        self.status = 2

    def deactivate(self):
        self.calls += 1
        self.status = 2

    def activate(self):
        self.calls += 1
        self.status = 1

    def reregister(self):
        self.calls += 1
        self.status = 2


def test_write_status_pause_resume_permissions_and_audit(admin_client) -> None:
    admin_csrf = _csrf(admin_client)
    _create_user(admin_client, admin_csrf, "operator1", "operator", OPERATOR_PASSWORD)
    _create_user(admin_client, admin_csrf, "viewer1", "viewer", VIEWER_PASSWORD)
    status = admin_client.get("/api/v1/onu-writes/status").json()
    assert status["feature_enabled"] is True
    assert status["paused"] is False
    assert status["rw_community_configured"] is False
    assert status["writable"] is False

    _configure_rw()
    status = admin_client.get("/api/v1/onu-writes/status").json()
    assert status["rw_community_configured"] is True
    assert status["writable"] is True
    assert {row["key"] for row in status["supported_operations"]} == {
        "update_description", "reset", "deactivate", "activate", "reregister"
    }

    op_csrf = login(admin_client, "operator1", OPERATOR_PASSWORD).json()["csrf_token"]
    assert admin_client.get("/api/v1/onu-writes/status").status_code == 200
    assert admin_client.post(
        "/api/v1/onu-writes/pause",
        json={"password": OPERATOR_PASSWORD},
        headers={"X-CSRF-Token": op_csrf},
    ).status_code == 403
    admin_csrf = login(admin_client, "admin", TEST_PASSWORD).json()["csrf_token"]

    wrong = admin_client.post(
        "/api/v1/onu-writes/pause",
        json={"password": "WrongPass#2026"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert wrong.status_code == 422
    assert admin_client.get("/api/v1/onu-writes/status").json()["paused"] is False

    paused = admin_client.post(
        "/api/v1/onu-writes/pause",
        json={"password": TEST_PASSWORD},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert paused.status_code == 200, paused.text
    assert paused.json()["paused"] is True
    status = admin_client.get("/api/v1/onu-writes/status").json()
    assert status["writable"] is False

    onu = _first_onu()
    blocked = admin_client.post(
        f"/api/v1/onus/{onu.id}/operations",
        json={
            "operation": "update_description",
            "params": {"description": "blocked-description"},
            "confirmed": True,
            "idempotency_key": uuid.uuid4().hex,
        },
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert blocked.status_code == 409
    assert "暂停" in blocked.json()["message"]

    resumed = admin_client.post(
        "/api/v1/onu-writes/resume",
        json={"password": TEST_PASSWORD},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert resumed.status_code == 200
    assert resumed.json()["paused"] is False
    assert admin_client.get("/api/v1/onu-writes/status").json()["writable"] is True

    view_csrf = login(admin_client, "viewer1", VIEWER_PASSWORD).json()["csrf_token"]
    assert admin_client.get("/api/v1/onu-writes/status").status_code == 403
    assert admin_client.get("/api/v1/onu-operations").status_code == 403
    assert admin_client.post(
        f"/api/v1/onus/{onu.id}/operations/preview",
        json={"operation": "update_description", "params": {"description": "x"}},
        headers={"X-CSRF-Token": view_csrf},
    ).status_code == 403

    login(admin_client, "admin", TEST_PASSWORD)
    actions = admin_client.get("/api/v1/audit?action=onu.write.switch").json()
    assert actions["total"] >= 3


def test_description_flow_preview_idempotency_readback_and_audit(admin_client) -> None:
    _configure_rw()
    csrf = _csrf(admin_client)
    onu = _first_onu()
    new_description = "阶段三-描述回读"
    preview = admin_client.post(
        f"/api/v1/onus/{onu.id}/operations/preview",
        json={"operation": "update_description", "params": {"description": new_description}},
        headers={"X-CSRF-Token": csrf},
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["allowed"] is True
    assert data["description_persisted"] is False
    assert any("未持久化" in warning for warning in data["warnings"])
    assert data["requirements"]["password"] is False

    key = uuid.uuid4().hex
    payload = {
        "operation": "update_description",
        "params": {"description": new_description},
        "confirmed": True,
        "idempotency_key": key,
    }
    created = admin_client.post(
        f"/api/v1/onus/{onu.id}/operations", json=payload, headers={"X-CSRF-Token": csrf}
    )
    assert created.status_code == 200, created.text
    op = _wait_op(admin_client, created.json()["id"])
    assert op["status"] == "success", op
    assert op["readback"]["description"] == new_description
    assert op["params"]["description"] == new_description

    repeat = admin_client.post(
        f"/api/v1/onus/{onu.id}/operations", json=payload, headers={"X-CSRF-Token": csrf}
    )
    assert repeat.status_code == 200
    assert repeat.json()["id"] == op["id"]
    with SessionLocal() as db:
        assert len(db.scalars(select(OnuOperation)).all()) == 1
    updated = admin_client.get(f"/api/v1/onus/{onu.id}").json()
    assert updated["description"] == new_description

    audit = admin_client.get("/api/v1/audit?action=onu.write").json()
    assert audit["total"] >= 1
    assert any(row["result"] == "success" for row in audit["items"])

    same = admin_client.post(
        f"/api/v1/onus/{onu.id}/operations/preview",
        json={"operation": "update_description", "params": {"description": new_description}},
        headers={"X-CSRF-Token": csrf},
    )
    assert same.status_code == 422


def test_high_risk_requires_confirm_password_and_operator_can_write(client) -> None:
    admin_csrf = login(client, "admin", TEST_PASSWORD).json()["csrf_token"]
    _create_user(client, admin_csrf, "operator1", "operator", OPERATOR_PASSWORD)
    _configure_rw()
    op_csrf = login(client, "operator1", OPERATOR_PASSWORD).json()["csrf_token"]
    onu = _first_onu()

    preview = client.post(
        f"/api/v1/onus/{onu.id}/operations/preview",
        json={"operation": "reset", "params": {}},
        headers={"X-CSRF-Token": op_csrf},
    ).json()
    assert preview["allowed"] is True
    assert preview["requirements"]["password"] is True
    assert preview["requirements"]["confirm_text"] is True

    base = {
        "operation": "reset",
        "params": {},
        "confirmed": True,
        "idempotency_key": uuid.uuid4().hex,
    }
    no_password = client.post(
        f"/api/v1/onus/{onu.id}/operations",
        json={**base, "confirm_text": onu.sn},
        headers={"X-CSRF-Token": op_csrf},
    )
    assert no_password.status_code == 422

    bad_confirm = client.post(
        f"/api/v1/onus/{onu.id}/operations",
        json={**base, "confirm_text": "wrong", "password": OPERATOR_PASSWORD},
        headers={"X-CSRF-Token": op_csrf},
    )
    assert bad_confirm.status_code == 422

    bad_password = client.post(
        f"/api/v1/onus/{onu.id}/operations",
        json={**base, "confirm_text": onu.sn, "password": "WrongPass#2026"},
        headers={"X-CSRF-Token": op_csrf},
    )
    assert bad_password.status_code == 422

    accepted = client.post(
        f"/api/v1/onus/{onu.id}/operations",
        json={**base, "confirm_text": str(onu.id), "password": OPERATOR_PASSWORD},
        headers={"X-CSRF-Token": op_csrf},
    )
    assert accepted.status_code == 200, accepted.text
    op = _wait_op(client, accepted.json()["id"], timeout=15)
    assert op["status"] == "success", op
    assert op["requested_by"] == "operator1"
    assert any(obs.get("run_status") == 2 for obs in op["readback"]["observations"])
    assert op["readback"]["run_status"] == 1

    listing = client.get("/api/v1/onu-operations")
    assert listing.status_code == 200
    assert listing.json()["total"] >= 1
    assert listing.json()["items"][0]["id"] == op["id"]

    # Re-login admin and check that the failed high-risk attempts were audited.
    login(client, "admin", TEST_PASSWORD)
    failures = client.get("/api/v1/audit?action=onu.write").json()
    assert any(row["result"] == "failure" for row in failures["items"])
    assert any(row["result"] == "success" for row in failures["items"])


def test_deactivate_then_activate_flow(admin_client) -> None:
    _configure_rw()
    csrf = _csrf(admin_client)
    onu = _first_onu()
    deactivated = _start(admin_client, csrf, onu.id, "deactivate", confirm_text=onu.sn,
                         password=TEST_PASSWORD)
    op = _wait_op(admin_client, deactivated["id"], timeout=12)
    assert op["status"] == "success", op
    assert op["readback"]["run_status"] == 2
    assert admin_client.get(f"/api/v1/onus/{onu.id}").json()["online_state"] == "offline"

    activated = _start(admin_client, csrf, onu.id, "activate", confirm_text=onu.sn,
                       password=TEST_PASSWORD)
    op2 = _wait_op(admin_client, activated["id"], timeout=12)
    assert op2["status"] == "success", op2
    assert op2["readback"]["run_status"] == 1
    assert admin_client.get(f"/api/v1/onus/{onu.id}").json()["online_state"] == "online"


def test_single_flight_validation_and_unsupported_operations(admin_client) -> None:
    _configure_rw()
    csrf = _csrf(admin_client)
    onu = _first_onu()
    pending_id = _make_pending("reset", {}, onu)

    blocked = admin_client.post(
        f"/api/v1/onus/{onu.id}/operations",
        json={
            "operation": "update_description",
            "params": {"description": "blocked-by-pending"},
            "confirmed": True,
            "idempotency_key": uuid.uuid4().hex,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked.status_code == 409
    assert "已有写操作" in blocked.json()["message"]

    import app.services.onu_writes as svc

    with SessionLocal() as db:
        row = db.get(OnuOperation, pending_id)
        assert row is not None
        row.status = "unknown"
        db.commit()

    bad_cases = [
        ("update_description", {"description": "a" * 129}),
        ("update_description", {"description": "line1\nline2"}),
        ("update_description", {"description": "   "}),
        ("reDiscovery", {}),
        ("delete", {}),
    ]
    for operation, params in bad_cases:
        response = admin_client.post(
            f"/api/v1/onus/{onu.id}/operations/preview",
            json={"operation": operation, "params": params},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 422, (operation, response.text)

    # Acquiring the in-process device gate must also block a new request.
    assert svc._try_acquire_gate(onu.device_id) is True
    try:
        gated = admin_client.post(
            f"/api/v1/onus/{onu.id}/operations",
            json={
                "operation": "update_description",
                "params": {"description": "blocked-by-gate"},
                "confirmed": True,
                "idempotency_key": uuid.uuid4().hex,
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert gated.status_code == 409
    finally:
        svc._release_gate(onu.device_id)


def test_timeout_is_unknown_and_not_retried_and_mismatch_fails(admin_client) -> None:
    _configure_rw()
    onu = _first_onu()
    op_id = _make_pending("reset", {}, onu)
    writer = _ReadbackWriter(fail_reset=True)
    onu_writes.execute_operation(op_id, writer=writer, poll_interval=0.01, recovery_timeout=0.05)
    with SessionLocal() as db:
        op = db.get(OnuOperation, op_id)
        assert op is not None
        assert op.status == "unknown"
        assert op.error and "未重试" in op.error
    assert writer.calls == 1

    mismatch_id = _make_pending("update_description", {"description": "expected"}, onu)
    mismatch_writer = _ReadbackWriter(description="old")
    mismatch_writer.set_description = lambda value: setattr(mismatch_writer, "description", "other")  # type: ignore[method-assign]
    onu_writes.execute_operation(mismatch_id, writer=mismatch_writer)
    with SessionLocal() as db:
        op2 = db.get(OnuOperation, mismatch_id)
        assert op2 is not None
        assert op2.status == "failed"
        assert "回读描述不一致" in (op2.error or "")


def test_unknown_error_and_interrupted_recovery(admin_client) -> None:
    _configure_rw()
    onu = _first_onu()
    failing = _make_pending("reset", {}, onu)
    writer = _ReadbackWriter(fail_reset=True)

    def _reject():
        writer.calls += 1
        raise SnmpWriteError("OLT rejected SET: error-status=16 (notWritable)")

    writer.reset = _reject  # type: ignore[method-assign]
    onu_writes.execute_operation(failing, writer=writer, poll_interval=0.01)
    with SessionLocal() as db:
        op = db.get(OnuOperation, failing)
        assert op is not None
        assert op.status == "failed"
        assert "notWritable" in (op.error or "")
    assert writer.calls == 1

    pending = _make_pending("reset", {}, onu)
    running = _make_pending("activate", {}, onu)
    with SessionLocal() as db:
        row = db.get(OnuOperation, running)
        assert row is not None
        row.status = "running"
        row.started_at = utc_now()
        db.commit()
    assert onu_writes.recover_interrupted_operations() >= 2
    with SessionLocal() as db:
        for op_id in (pending, running):
            row = db.get(OnuOperation, op_id)
            assert row is not None
            assert row.status == "unknown"
            assert "服务重启" in (row.error or "")
    with SessionLocal() as db:
        actions = db.scalars(select(AuditLog).where(AuditLog.action == "onu.write")).all()
        assert actions
