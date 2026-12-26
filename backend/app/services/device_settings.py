from __future__ import annotations

import ipaddress
import json
import re

from sqlalchemy.orm import Session

from app.core.crypto import encrypt_secret
from app.core.timeutils import utc_now
from app.models import Device
from app.services.auth import record_audit

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)"
    r"(?:\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?))*$"
)


class DeviceSettingsError(ValueError):
    """User-facing invalid setting (do not leak secrets in messages)."""


def normalize_device_name(value: str) -> str:
    name = value.strip()
    if not name or len(name) > 100:
        raise DeviceSettingsError("设备名称需为 1–100 个字符")
    if any(ord(ch) < 32 for ch in name):
        raise DeviceSettingsError("设备名称不能包含控制字符")
    return name


def normalize_olt_host(value: str) -> str:
    host = value.strip()
    if not host or len(host) > 255:
        raise DeviceSettingsError("OLT 管理地址不能为空，且不超过 255 个字符")
    try:
        ipaddress.IPv4Address(host)
        return host
    except ValueError:
        pass
    if re.fullmatch(r"[\d.]+", host):
        raise DeviceSettingsError("OLT 管理地址须为有效 IPv4 地址（四段 0–255）或主机名")
    if not _HOSTNAME_RE.fullmatch(host):
        raise DeviceSettingsError("OLT 管理地址须为 IPv4 地址或有效主机名，例如 192.0.2.10")
    return host


def normalize_ro_community(value: str | None) -> str | None:
    """Return the new community, or None when the stored one should be kept."""
    if value is None or value == "":
        return None
    if value.strip() != value:
        raise DeviceSettingsError("只读 community 首尾不能包含空白字符")
    if not 8 <= len(value) <= 128:
        raise DeviceSettingsError("只读 community 长度需为 8–128 个字符")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise DeviceSettingsError("只读 community 不能包含空白或控制字符")
    return value


def update_device_settings(
    db: Session,
    device: Device,
    *,
    name: str,
    host: str,
    snmp_port: int,
    community_ro: str | None,
    client_ip: str | None,
    user_id: int,
    username: str,
) -> tuple[Device, bool, bool]:
    """Apply an OLT polling-target change to the panel's local database.

    This only configures the panel's own SNMP client; it never talks to the OLT
    for configuration. The read-only community is encrypted at rest and is not
    returned to the caller or written to audit records.

    Returns (device, target_changed, name_changed).
    """
    if device.mode != "snmp":
        raise DeviceSettingsError("当前为模拟模式，不能修改轮询目标")

    normalized_name = normalize_device_name(name)
    normalized_host = normalize_olt_host(host)
    normalized_community = normalize_ro_community(community_ro)
    if not 1 <= snmp_port <= 65535:
        raise DeviceSettingsError("SNMP 端口需在 1–65535 之间")

    old_target = f"{device.host}:{device.snmp_port}"
    new_target = f"{normalized_host}:{snmp_port}"
    target_changed = (
        normalized_host != device.host
        or snmp_port != device.snmp_port
        or normalized_community is not None
    )
    name_changed = normalized_name != device.name

    device.name = normalized_name
    device.host = normalized_host
    device.snmp_port = snmp_port
    if normalized_community is not None:
        device.community_ro_enc = encrypt_secret(normalized_community)
    if target_changed:
        # Old snapshot belongs to the previous target. Keep the rows for
        # history/context, but make freshness explicit until the next poll.
        device.status = "unknown"
        device.last_success_at = None
        device.last_error = None
        device.poll_duration_ms = None
        device.consecutive_failures = 0
    device.updated_at = utc_now()
    db.add(device)

    record_audit(
        db,
        action="device.update",
        result="ok",
        client_ip=client_ip,
        user_id=user_id,
        username=username,
        target=f"{old_target} -> {new_target}",
        params_sanitized=json.dumps(
            {
                "name_changed": name_changed,
                "host": normalized_host,
                "snmp_port": snmp_port,
                "community_ro_changed": normalized_community is not None,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    )
    db.commit()
    db.refresh(device)
    return device, target_changed, name_changed
