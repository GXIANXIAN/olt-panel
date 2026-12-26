from __future__ import annotations

import logging

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.crypto import encrypt_secret, ensure_secret_key
from app.core.database import SessionLocal
from app.models import Device
from app.services.alert_rules import seed_alert_rules
from app.services.settings import seed_settings

logger = logging.getLogger(__name__)


def seed_default_device() -> None:
    """Create the single MVP device row from environment settings if absent.

    The SNMP community is encrypted at rest with the key in the data directory.
    No community is ever returned by the API.
    """
    settings = get_settings()
    settings.ensure_directories()
    ensure_secret_key()

    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(Device)) or 0
        if count:
            seed_settings(db)
            seed_alert_rules(db)
            return
        if settings.mode == "snmp":
            if not settings.snmp_community:
                raise RuntimeError(
                    "PANEL_MODE=snmp requires PANEL_SNMP_COMMUNITY (read-only community)"
                )
            device = Device(
                name=settings.olt_name,
                host=settings.olt_host,
                snmp_port=settings.olt_snmp_port,
                version="v2c",
                community_ro_enc=encrypt_secret(settings.snmp_community),
                mode="snmp",
                poll_interval=settings.poll_interval_seconds,
                enabled=True,
                status="unknown",
            )
        else:
            device = Device(
                name="MA5608T 实验局（模拟）",
                host="mock",
                snmp_port=settings.olt_snmp_port,
                version="v2c",
                community_ro_enc=None,
                mode="mock",
                poll_interval=settings.poll_interval_seconds,
                enabled=True,
                status="unknown",
            )
        db.add(device)
        db.commit()
        logger.info("seeded default device id=%s mode=%s", device.id, device.mode)
        seed_settings(db)
        seed_alert_rules(db)
