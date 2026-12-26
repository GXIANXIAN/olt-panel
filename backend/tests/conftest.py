from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[2]
TEST_DATA_DIR = ROOT / ".tmp" / "test-data"
TEST_PASSWORD = "TestAdmin#2026"

shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)
TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
os.environ["PANEL_DATA_DIR"] = str(TEST_DATA_DIR)
os.environ["PANEL_MODE"] = "mock"
os.environ["PANEL_POLLING_ENABLED"] = "false"
os.environ.pop("PANEL_DATABASE_URL", None)
os.environ.pop("PANEL_SNMP_COMMUNITY", None)

from app import models  # noqa: E402,F401
from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.core.timeutils import utc_now  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Device, User  # noqa: E402
from app.poller.mock import MockSource  # noqa: E402
from app.services.auth import login_throttle  # noqa: E402
from app.services.bootstrap import seed_default_device  # noqa: E402
from app.services.polling import _apply_snapshot_or_error  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_data():
    login_throttle.reset()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed_default_device()
    with SessionLocal() as db:
        db.add(
            User(
                username="admin",
                password_hash=hash_password(TEST_PASSWORD),
                role="admin",
                disabled=False,
            )
        )
        db.commit()
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        assert device is not None
        device_id = device.id
    snapshot = MockSource().collect(utc_now())
    _apply_snapshot_or_error(device_id, snapshot, None, 42, utc_now())
    yield
    login_throttle.reset()


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def login(client: TestClient, username: str = "admin", password: str = TEST_PASSWORD):
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return response


@pytest.fixture
def admin_client(client):
    login(client)
    return client
