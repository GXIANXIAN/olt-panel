from __future__ import annotations

from conftest import TEST_PASSWORD, login
from sqlalchemy import select

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import AuditLog, Device, User

OLD_COMMUNITY = "old-read-community-123"
NEW_COMMUNITY = "new-read-community-456"


def _csrf(client) -> str:
    return client.get("/api/v1/auth/me").json()["csrf_token"]


def _make_snmp_device() -> None:
    with SessionLocal() as db:
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        assert device is not None
        device.mode = "snmp"
        device.host = "192.0.2.10"
        device.snmp_port = 161
        device.name = "MA5608T"
        device.community_ro_enc = encrypt_secret(OLD_COMMUNITY)
        db.commit()


def _payload(**overrides) -> dict:
    value = {
        "name": "MA5608T",
        "host": "192.0.2.11",
        "snmp_port": 1161,
        "community_ro": "",
        "current_password": TEST_PASSWORD,
    }
    value.update(overrides)
    return value


def test_device_update_rejects_mock_mode(admin_client):
    csrf = _csrf(admin_client)
    response = admin_client.put(
        "/api/v1/device",
        json=_payload(),
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "conflict"
    assert "模拟模式" in response.json()["message"]


def test_device_update_requires_csrf_password_and_valid_fields(admin_client):
    _make_snmp_device()
    csrf = _csrf(admin_client)

    no_csrf = admin_client.put("/api/v1/device", json=_payload())
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "forbidden"

    bad_password = admin_client.put(
        "/api/v1/device",
        json=_payload(current_password="definitely-wrong"),
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_password.status_code == 403
    assert bad_password.json()["message"] == "管理员密码确认失败"

    with SessionLocal() as db:
        denied = db.scalar(
            select(AuditLog)
            .where(AuditLog.action == "device.update", AuditLog.result == "denied")
            .order_by(AuditLog.id.desc())
            .limit(1)
        )
        assert denied is not None
        assert denied.target == "192.0.2.11:1161"
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        assert device is not None
        assert device.host == "192.0.2.10"
        assert device.snmp_port == 161

    bad_host = admin_client.put(
        "/api/v1/device",
        json=_payload(host="not a host!"),
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_host.status_code == 422
    assert "OLT 管理地址" in bad_host.json()["message"]

    malformed_ipv4 = admin_client.put(
        "/api/v1/device",
        json=_payload(host="192.0.2.999"),
        headers={"X-CSRF-Token": csrf},
    )
    assert malformed_ipv4.status_code == 422
    assert "IPv4" in malformed_ipv4.json()["message"]

    bad_port = admin_client.put(
        "/api/v1/device",
        json=_payload(snmp_port=70000),
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_port.status_code == 422

    short_community = admin_client.put(
        "/api/v1/device",
        json=_payload(community_ro="short"),
        headers={"X-CSRF-Token": csrf},
    )
    assert short_community.status_code == 422


def test_device_update_switches_target_and_handles_community(admin_client):
    _make_snmp_device()
    csrf = _csrf(admin_client)
    before = admin_client.get("/api/v1/device").json()
    assert before["community_configured"] is True
    assert before["data_stale"] is False
    assert before["last_success_at"] is not None

    changed = admin_client.put(
        "/api/v1/device",
        json=_payload(
            name="MA5608T 备机",
            host="10.20.30.40",
            snmp_port=1161,
            community_ro="",
        ),
        headers={"X-CSRF-Token": csrf},
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["host"] == "10.20.30.40"
    assert body["snmp_port"] == 1161
    assert body["name"] == "MA5608T 备机"
    assert body["community_configured"] is True
    assert body["status"] == "unknown"
    assert body["last_success_at"] is None
    assert body["data_stale"] is True
    assert OLD_COMMUNITY not in changed.text
    assert "community_ro" not in body

    with SessionLocal() as db:
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        assert device is not None
        assert device.host == "10.20.30.40"
        assert device.snmp_port == 1161
        assert device.name == "MA5608T 备机"
        assert device.community_ro_enc
        assert decrypt_secret(device.community_ro_enc) == OLD_COMMUNITY
        audit = db.scalar(
            select(AuditLog)
            .where(AuditLog.action == "device.update", AuditLog.result == "ok")
            .order_by(AuditLog.id.desc())
            .limit(1)
        )
        assert audit is not None
        assert audit.target == "192.0.2.10:161 -> 10.20.30.40:1161"
        assert OLD_COMMUNITY not in (audit.params_sanitized or "")
        assert NEW_COMMUNITY not in (audit.params_sanitized or "")

    # A new community replaces the encrypted value and is never echoed.
    replaced = admin_client.put(
        "/api/v1/device",
        json=_payload(
            name="MA5608T 备机",
            host="10.20.30.40",
            snmp_port=1161,
            community_ro=NEW_COMMUNITY,
        ),
        headers={"X-CSRF-Token": csrf},
    )
    assert replaced.status_code == 200, replaced.text
    assert NEW_COMMUNITY not in replaced.text
    assert replaced.json()["community_configured"] is True
    with SessionLocal() as db:
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        assert device is not None
        assert decrypt_secret(device.community_ro_enc) == NEW_COMMUNITY


def test_device_update_rejects_non_admin(client):
    with SessionLocal() as db:
        db.add(
            User(
                username="viewer",
                password_hash=hash_password("ViewerPass#2026"),
                role="viewer",
                disabled=False,
            )
        )
        db.commit()
    login(client, username="viewer", password="ViewerPass#2026")
    csrf = _csrf(client)
    response = client.put(
        "/api/v1/device",
        json=_payload(),
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 403
    assert response.json()["message"] == "仅管理员可修改轮询目标"
