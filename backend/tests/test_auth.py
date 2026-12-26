from __future__ import annotations

from conftest import TEST_PASSWORD, login


def test_health_is_public(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["poller_running"] is False
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_login_me_logout_flow(client):
    wrong = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "definitely-wrong"}
    )
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "unauthorized"
    assert client.get("/api/v1/auth/me").status_code == 401

    response = login(client)
    assert response.json()["user"]["username"] == "admin"
    assert response.json()["user"]["role"] == "admin"
    csrf = response.json()["csrf_token"]
    assert csrf
    assert "olt_panel_session" in client.cookies

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["csrf_token"] == csrf

    denied = client.post("/api/v1/auth/logout")
    assert denied.status_code == 403

    logged_out = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert logged_out.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_validation_error_shape_does_not_echo_secrets(client):
    response = client.post("/api/v1/auth/login", json={"username": "admin"})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert "detail" in body
    assert any(item["loc"].endswith("password") for item in body["detail"])
    text = response.text
    assert "definitely-wrong" not in text
    assert "input" not in text


def test_login_failures_lock_after_threshold(client):
    for _ in range(5):
        r = client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "wrong-password"}
        )
        assert r.status_code == 401
    locked = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": TEST_PASSWORD}
    )
    assert locked.status_code == 429
    assert locked.json()["code"] == "too_many_requests"
    assert "Retry-After" in locked.headers


def test_monitoring_requires_login(client):
    for path in ("/api/v1/overview", "/api/v1/boards", "/api/v1/onus"):
        response = client.get(path)
        assert response.status_code == 401
        assert response.json()["code"] == "unauthorized"
