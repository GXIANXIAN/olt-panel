"""Controlled ONU write operations (phase 3).

Only the four operations verified on the lab OLT are supported:
description update, reset, activate/deactivate and re-register.
No delete/unbind, re-discovery, template binding, provisioning or CLI path.

Execution model: a validated request is persisted as pending, a background
thread performs one SET, a read-back confirms the result, and the operation is
finalized (success / failed / unknown). There is no automatic retry after an
ambiguous SET timeout.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.database import SessionLocal
from app.core.security import verify_password
from app.core.timeutils import utc_now
from app.models import Device, Onu, OnuOperation, Setting
from app.poller.snmp_write import (
    SnmpOnuWriter,
    SnmpWriteError,
    SnmpWriteTimeout,
)
from app.services.auth import record_audit
from app.services.settings import get_setting_int, set_setting

logger = logging.getLogger(__name__)

RW_COMMUNITY_SETTING = "snmp_rw_community_encrypted"
PAUSED_SETTING = "onu_writes_paused"

OPERATION_LABELS: dict[str, str] = {
    "update_description": "修改描述",
    "reset": "复位 ONT",
    "deactivate": "去激活",
    "activate": "激活",
    "reregister": "重新注册",
}
SUPPORTED_OPERATIONS: tuple[str, ...] = tuple(OPERATION_LABELS)
HIGH_RISK_OPERATIONS = {"reset", "deactivate", "activate", "reregister"}
TERMINAL_STATUSES = {"success", "failed", "unknown"}
STATUS_LABELS = {
    "pending": "等待执行",
    "running": "执行中",
    "success": "成功",
    "failed": "失败",
    "unknown": "结果未知",
}


class OnuWriteError(Exception):
    def __init__(self, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# In-process device gates. The DB pending check is the durable guard; this gate
# closes the small race between request validation and operation creation.
_gate_guard = threading.Lock()
_gates: dict[int, threading.Lock] = {}


def _try_acquire_gate(device_id: int) -> bool:
    with _gate_guard:
        lock = _gates.setdefault(device_id, threading.Lock())
    return lock.acquire(blocking=False)


def _release_gate(device_id: int) -> None:
    with _gate_guard:
        lock = _gates.get(device_id)
    if lock is not None and lock.locked():
        lock.release()


class MockOnuWriter:
    """Small in-memory writer used only for mock/development mode and tests."""

    def __init__(self, *, description: str = "", run_status: int = 1, active: int = 1) -> None:
        self.description = description
        self.run_status = run_status
        self.active = active
        self.entry_status = 1
        self._auto_online_at: float | None = None

    def _tick(self) -> None:
        if self._auto_online_at is not None and time.monotonic() >= self._auto_online_at:
            self.run_status = 1
            self._auto_online_at = None

    def get_run_status(self) -> int:
        self._tick()
        return self.run_status

    def get_description(self) -> str:
        return self.description

    def get_active(self) -> int:
        return self.active

    def get_entry_status(self) -> int:
        return self.entry_status

    def set_description(self, value: str) -> None:
        self.description = value

    def reset(self) -> None:
        self.run_status = 2
        self._auto_online_at = time.monotonic() + 0.8

    def deactivate(self) -> None:
        self.active = 2
        self.run_status = 2
        self._auto_online_at = None

    def activate(self) -> None:
        self.active = 1
        self.run_status = 1
        self._auto_online_at = None

    def reregister(self) -> None:
        self.run_status = 2
        self._auto_online_at = time.monotonic() + 0.6


def get_rw_community(db: Session) -> str | None:
    row = db.get(Setting, RW_COMMUNITY_SETTING)
    if row is None or not row.value:
        return None
    try:
        return decrypt_secret(row.value)
    except Exception:  # noqa: BLE001 - invalid ciphertext means unavailable
        logger.warning("stored read-write community cannot be decrypted")
        return None


def rw_community_configured(db: Session) -> bool:
    return get_rw_community(db) is not None


def set_rw_community(db: Session, community: str) -> None:
    value = community.strip()
    if len(value) < 8 or len(value) > 64:
        raise OnuWriteError("读写 community 长度必须为 8–64 个字符")
    if not value.isascii() or not value.isalnum():
        raise OnuWriteError("读写 community 只能包含 ASCII 字母和数字")
    set_setting(db, RW_COMMUNITY_SETTING, encrypt_secret(value) or "")


def is_paused(db: Session) -> bool:
    return get_setting_int(db, PAUSED_SETTING, 0) == 1


def get_write_status(db: Session) -> dict[str, Any]:
    settings = get_settings()
    device = db.scalar(select(Device).order_by(Device.id).limit(1))
    paused = is_paused(db)
    rw_configured = rw_community_configured(db)
    pending = db.scalar(
        select(OnuOperation)
        .where(OnuOperation.status.in_(("pending", "running")))
        .order_by(OnuOperation.id.desc())
        .limit(1)
    )
    feature_enabled = bool(settings.onu_write_enabled)
    writable = feature_enabled and not paused and rw_configured
    return {
        "feature_enabled": feature_enabled,
        "paused": paused,
        "rw_community_configured": rw_configured,
        "mode": device.mode if device is not None else "unknown",
        "writable": writable,
        "pending": pending is not None,
        "pending_operation_id": pending.id if pending is not None else None,
        "supported_operations": [
            {
                "key": key,
                "label": OPERATION_LABELS[key],
                "high_risk": key in HIGH_RISK_OPERATIONS,
            }
            for key in SUPPORTED_OPERATIONS
        ],
        "unsupported_operations": ["reDiscovery", "delete/unbind", "templates", "new authorization"],
        "description_persistence_note": (
            "描述修改仅作用于 OLT 当前运行配置，未写入启动配置；OLT 重启后可能回退。"
            "需在 OLT 维护窗口人工执行 save。"
        ),
        "generated_at": utc_now(),
    }


def set_paused(db: Session, paused: bool, *, auth: Any, client_ip: str | None) -> dict[str, Any]:
    set_setting(db, PAUSED_SETTING, "1" if paused else "0")
    record_audit(
        db,
        action="onu.write.switch",
        result="ok",
        client_ip=client_ip,
        user_id=auth.user.id,
        username=auth.user.username,
        target="onu-writes",
        params_sanitized=json.dumps({"paused": paused}, ensure_ascii=False),
    )
    db.commit()
    return get_write_status(db)


def _parse_description_params(params: dict[str, Any]) -> str:
    if set(params) - {"description"}:
        raise OnuWriteError("描述修改只接受 description 参数")
    raw = params.get("description")
    if not isinstance(raw, str):
        raise OnuWriteError("请输入新的描述")
    value = raw.strip()
    if not value:
        raise OnuWriteError("描述不能为空")
    if any(ch in value for ch in ("\r", "\n", "\t", "\x00")):
        raise OnuWriteError("描述不能包含换行、制表符或空字符")
    if len(value.encode("utf-8")) > 128:
        raise OnuWriteError("描述不能超过 128 字节（UTF-8）")
    return value


def _parse_params(operation: str, params: dict[str, Any]) -> dict[str, Any]:
    if operation not in OPERATION_LABELS:
        raise OnuWriteError("不支持的写操作")
    if operation == "update_description":
        return {"description": _parse_description_params(params)}
    if params:
        raise OnuWriteError(f"{OPERATION_LABELS[operation]} 不接受额外参数")
    return {}


def _next_confirm_texts(onu: Onu) -> set[str]:
    return {onu.sn.upper(), str(onu.id)}


def _warnings_for(operation: str, onu: Onu) -> list[str]:
    if operation == "update_description":
        return [
            "仅修改 OLT 当前运行配置，未持久化；OLT 重启后可能回退。",
            "需在 OLT 维护窗口由 OLT 侧人工执行 save 才会写入启动配置。",
        ]
    if operation == "reset":
        return [
            "复位会让 ONT 短暂离线后重新上线；实测约 52 秒恢复。",
            "复位期间 PON 0/1/0 会短暂 Down，可能触发并自动恢复告警；同 PON 其他业务也可能受影响。",
            "执行前请确认维护窗口；若超时/结果未知，不会自动重试。",
        ]
    if operation == "deactivate":
        return [
            "去激活会让 ONU 离线，且不会自动恢复；必须随后执行“激活”。",
            "去激活期间 PON 0/1/0 会短暂 Down，可能触发并自动恢复告警。",
        ]
    if operation == "activate":
        return [
            "激活是去激活后的恢复操作；等待回读上线，实测约 31 秒。",
            "恢复期间同 PON 业务可能短暂受影响。",
        ]
    if operation == "reregister":
        return [
            "重新注册会让 ONT 重新注册；实测约 8 秒恢复。",
            "期间 PON 0/1/0 短暂 Down，可能触发并自动恢复告警。",
            "若超时/结果未知，不会自动重试。",
        ]
    return []


def get_operation(db: Session, operation_id: int) -> OnuOperation | None:
    return db.get(OnuOperation, operation_id)


def operation_to_dict(op: OnuOperation) -> dict[str, Any]:
    return {
        "id": op.id,
        "device_id": op.device_id,
        "onu_id": op.onu_id,
        "onu_sn": op.onu_sn,
        "onu_description": op.onu_description,
        "operation": op.operation,
        "operation_label": OPERATION_LABELS.get(op.operation, op.operation),
        "params": json.loads(op.params_json or "{}"),
        "status": op.status,
        "status_label": STATUS_LABELS.get(op.status, op.status),
        "readback": json.loads(op.readback_json) if op.readback_json else None,
        "error": op.error,
        "requested_by": op.requested_by,
        "source_ip": op.source_ip,
        "idempotency_key": op.idempotency_key,
        "requested_at": op.requested_at,
        "started_at": op.started_at,
        "finished_at": op.finished_at,
        "duration_ms": op.duration_ms,
    }


def list_operations(
    db: Session, *, status: str | None = None, page: int = 1, page_size: int = 20
) -> tuple[list[OnuOperation], int]:
    page = max(1, page)
    page_size = min(max(page_size, 1), 100)
    stmt = select(OnuOperation)
    count_stmt = select(func.count()).select_from(OnuOperation)
    if status:
        stmt = stmt.where(OnuOperation.status == status)
        count_stmt = count_stmt.where(OnuOperation.status == status)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        stmt.order_by(OnuOperation.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return list(rows), total


def _build_preview(
    db: Session, onu: Onu, operation: str, params: dict[str, Any]
) -> dict[str, Any]:
    status = get_write_status(db)
    warnings = _warnings_for(operation, onu)
    high_risk = operation in HIGH_RISK_OPERATIONS
    if operation == "update_description":
        new_value = params["description"]
        if new_value == (onu.description or "").strip():
            raise OnuWriteError("新描述与当前描述相同")
    else:
        new_value = None
    blocked: str | None = None
    if not status["feature_enabled"]:
        blocked = "写功能总开关已关闭（部署配置 PANEL_ONU_WRITE_ENABLED=false）"
    elif status["paused"]:
        blocked = "写操作已被管理员暂停；请先在页面恢复。"
    elif not status["rw_community_configured"]:
        blocked = "未配置独立读写 community，无法执行写操作。"
    elif status["pending"]:
        blocked = "已有写操作正在进行，请等待完成后再试。"
    elif onu.if_index is None:
        blocked = "尚未取得 ONU 的 SNMP 索引（等待下一轮轮询完成后重试）。"
    return {
        "allowed": blocked is None,
        "blocked_reason": blocked,
        "onu": {
            "id": onu.id,
            "sn": onu.sn,
            "description": onu.description,
            "online_state": onu.online_state,
            "board_slot": onu.board_slot,
            "port_no": onu.port_no,
            "onu_id": onu.onu_id,
        },
        "operation": operation,
        "operation_label": OPERATION_LABELS[operation],
        "high_risk": high_risk,
        "warnings": warnings,
        "requirements": {
            "confirmed": True,
            "password": high_risk,
            "confirm_text": high_risk,
            "confirm_hint": "请输入 ONU 的 SN 或 ID 确认：" if high_risk else None,
            "confirm_values_hint": f"SN：{onu.sn}　ID：{onu.id}" if high_risk else None,
        },
        "current_description": onu.description,
        "proposed_description": new_value,
        "description_persisted": False if operation == "update_description" else None,
        "mode": status["mode"],
        "paused": status["paused"],
    }


def preview_operation(
    db: Session, onu: Onu, operation: str, params: dict[str, Any] | None
) -> dict[str, Any]:
    parsed = _parse_params(operation, params or {})
    return _build_preview(db, onu, operation, parsed)


def _audit_rejection(
    db: Session,
    *,
    auth: Any,
    onu: Onu,
    operation: str,
    reason: str,
    client_ip: str | None,
) -> None:
    try:
        record_audit(
            db,
            action="onu.write",
            result="failure",
            client_ip=client_ip,
            user_id=auth.user.id,
            username=auth.user.username,
            target=f"onu:{onu.id}",
            params_sanitized=json.dumps(
                {"operation": operation, "reason": reason[:200]}, ensure_ascii=False
            ),
        )
        db.commit()
    except Exception:  # noqa: BLE001 - audit must not mask the original error
        db.rollback()
        logger.exception("failed to audit rejected ONU write")


def begin_operation(
    db: Session,
    *,
    auth: Any,
    onu: Onu,
    operation: str,
    params: dict[str, Any] | None,
    confirmed: bool,
    confirm_text: str,
    password: str | None,
    idempotency_key: str,
    client_ip: str | None,
) -> tuple[OnuOperation, bool]:
    """Validate and create a pending operation. Returns (operation, created)."""
    key = idempotency_key.strip()
    if not (8 <= len(key) <= 80):
        raise OnuWriteError("幂等键长度必须为 8–80 个字符")
    parsed = _parse_params(operation, params or {})
    existing = db.scalar(select(OnuOperation).where(OnuOperation.idempotency_key == key))
    if existing is not None:
        if existing.onu_id == onu.id and existing.operation == operation:
            return existing, False
        raise OnuWriteError("该幂等键已用于其他写操作，请刷新页面后重试", status_code=409)

    gate_acquired = False
    try:
        status = get_write_status(db)
        if not status["feature_enabled"]:
            raise OnuWriteError("写功能总开关已关闭", status_code=409)
        if status["paused"]:
            raise OnuWriteError("写操作已被管理员暂停，请先恢复", status_code=409)
        if not status["rw_community_configured"]:
            raise OnuWriteError("未配置独立读写 community，无法执行写操作", status_code=409)
        if status["pending"]:
            raise OnuWriteError("已有写操作正在进行，请等待完成后再试", status_code=409)
        if onu.if_index is None:
            raise OnuWriteError("尚未取得 ONU 的 SNMP 索引，请等待下一轮轮询后重试", status_code=409)
        if not confirmed:
            raise OnuWriteError("请先确认操作预览与影响")
        if operation == "update_description" and parsed["description"] == (onu.description or "").strip():
            raise OnuWriteError("新描述与当前描述相同")
        if operation in HIGH_RISK_OPERATIONS:
            if not confirm_text or confirm_text.strip().upper() not in _next_confirm_texts(onu):
                raise OnuWriteError("确认文本不匹配：请输入该 ONU 的 SN 或 ID")
            if not password or not verify_password(password, auth.user.password_hash):
                raise OnuWriteError("当前账号密码验证失败；高危操作需要重新验证密码")
        if not _try_acquire_gate(onu.device_id):
            raise OnuWriteError("已有写操作正在执行，请等待完成后再试", status_code=409)
        gate_acquired = True
        # Re-check the durable pending guard after acquiring the gate.
        pending = db.scalar(
            select(OnuOperation).where(
                OnuOperation.device_id == onu.device_id,
                OnuOperation.status.in_(("pending", "running")),
            )
        )
        if pending is not None:
            raise OnuWriteError("已有写操作正在进行，请等待完成后再试", status_code=409)
        existing = db.scalar(select(OnuOperation).where(OnuOperation.idempotency_key == key))
        if existing is not None:
            if existing.onu_id == onu.id and existing.operation == operation:
                _release_gate(onu.device_id)
                gate_acquired = False
                return existing, False
            raise OnuWriteError("该幂等键已用于其他写操作", status_code=409)

        now = utc_now()
        op = OnuOperation(
            device_id=onu.device_id,
            onu_id=onu.id,
            onu_sn=onu.sn,
            onu_description=onu.description,
            operation=operation,
            params_json=json.dumps(parsed, ensure_ascii=False),
            status="pending",
            requested_by=auth.user.username,
            source_ip=client_ip,
            idempotency_key=key,
            requested_at=now,
        )
        db.add(op)
        db.flush()
        record_audit(
            db,
            action="onu.write.request",
            result="ok",
            client_ip=client_ip,
            user_id=auth.user.id,
            username=auth.user.username,
            target=f"onu:{onu.id}",
            params_sanitized=json.dumps(
                {"operation": operation, "params": parsed, "idempotency_key": key},
                ensure_ascii=False,
            ),
        )
        db.commit()
        db.refresh(op)
        return op, True
    except OnuWriteError as exc:
        db.rollback()
        if gate_acquired:
            _release_gate(onu.device_id)
        _audit_rejection(
            db, auth=auth, onu=onu, operation=operation, reason=str(exc), client_ip=client_ip
        )
        raise
    except Exception:
        db.rollback()
        if gate_acquired:
            _release_gate(onu.device_id)
        raise


def _writer_for(db: Session, device: Device, onu: Onu) -> Any:
    if device.mode == "mock":
        return MockOnuWriter(
            description=onu.description or "",
            run_status=1 if onu.online_state == "online" else 2,
            active=1 if onu.online_state == "online" else 2,
        )
    community = get_rw_community(db)
    if not community:
        raise OnuWriteError("未配置独立读写 community", status_code=409)
    if onu.if_index is None:
        raise OnuWriteError("尚未取得 ONU 的 SNMP 索引", status_code=409)
    return SnmpOnuWriter(
        host=device.host,
        port=device.snmp_port,
        community=community,
        if_index=onu.if_index,
        ont_index=onu.onu_id,
        timeout=get_settings().snmp_timeout_seconds,
    )


def _wait_online(
    writer: Any,
    *,
    poll_interval: float,
    timeout: float,
    require_offline: bool,
) -> tuple[bool, list[dict[str, Any]], str | None]:
    started = time.monotonic()
    deadline = started + timeout
    observations: list[dict[str, Any]] = []
    saw_offline = False
    online_streak = 0
    last_error: str | None = None
    while True:
        elapsed = round(time.monotonic() - started, 2)
        try:
            state = writer.get_run_status()
            observations.append({"elapsed_s": elapsed, "run_status": state})
            last_error = None
        except Exception as exc:  # noqa: BLE001 - keep trying readback until deadline
            state = None
            last_error = f"{type(exc).__name__}: {exc}"
            observations.append({"elapsed_s": elapsed, "run_status": None, "error": last_error})
        if state == 2:
            saw_offline = True
            online_streak = 0
        elif state == 1:
            online_streak += 1
            if online_streak >= 2 and (saw_offline or not require_offline):
                return True, observations, None
        else:
            online_streak = 0
        if time.monotonic() >= deadline:
            detail = f"在 {timeout:.0f} 秒内未观察到回读上线"
            if require_offline and not saw_offline:
                detail = f"在 {timeout:.0f} 秒内未观察到离线→上线过渡"
            if last_error:
                detail += f"；最后错误：{last_error}"
            return False, observations, detail
        time.sleep(min(poll_interval, max(0.01, deadline - time.monotonic())))


def _wait_offline(
    writer: Any, *, poll_interval: float, timeout: float
) -> tuple[bool, list[dict[str, Any]], str | None]:
    started = time.monotonic()
    deadline = started + timeout
    observations: list[dict[str, Any]] = []
    last_error: str | None = None
    while True:
        elapsed = round(time.monotonic() - started, 2)
        try:
            state = writer.get_run_status()
            observations.append({"elapsed_s": elapsed, "run_status": state})
            last_error = None
            if state == 2:
                return True, observations, None
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {exc}"
            observations.append({"elapsed_s": elapsed, "run_status": None, "error": last_error})
        if time.monotonic() >= deadline:
            detail = f"在 {timeout:.0f} 秒内未观察到离线回读"
            if last_error:
                detail += f"；最后错误：{last_error}"
            return False, observations, detail
        time.sleep(min(poll_interval, max(0.01, deadline - time.monotonic())))


def _safe_readback(writer: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, getter in (
        ("description", writer.get_description),
        ("run_status", writer.get_run_status),
        ("active", writer.get_active),
        ("entry_status", writer.get_entry_status),
    ):
        try:
            result[key] = getter()
        except Exception as exc:  # noqa: BLE001 - readback diagnostics only
            result[f"{key}_error"] = f"{type(exc).__name__}: {exc}"
    return result


def _apply_success_to_local_onu(
    db: Session, device: Device, onu: Onu, operation: str, parsed: dict[str, Any]
) -> None:
    if device.mode != "mock":
        return
    now = utc_now()
    if operation == "update_description":
        onu.description = parsed["description"]
    elif operation == "deactivate":
        onu.online_state = "offline"
        onu.last_state_change_at = now
    elif operation in {"activate", "reset", "reregister"}:
        onu.online_state = "online"
        onu.last_state_change_at = now
    onu.updated_at = now


def execute_operation(
    operation_id: int,
    *,
    writer: Any | None = None,
    poll_interval: float = 2.0,
    recovery_timeout: float = 120.0,
    deactivate_timeout: float = 30.0,
) -> None:
    """Run one pending operation synchronously (background thread target)."""
    with SessionLocal() as db:
        op = db.get(OnuOperation, operation_id)
        if op is None:
            return
        if op.status != "pending":
            return
        now = utc_now()
        op.status = "running"
        op.started_at = now
        db.commit()
        started = time.monotonic()
        parsed = json.loads(op.params_json or "{}")
        onu = db.get(Onu, op.onu_id) if op.onu_id is not None else None
        device = db.get(Device, op.device_id)
        final_status = "failed"
        final_error: str | None = None
        readback: dict[str, Any] = {"observations": []}
        active_writer: Any | None = None
        try:
            if onu is None or device is None:
                raise OnuWriteError("目标 ONU 或设备记录不存在")
            active_writer = writer if writer is not None else _writer_for(db, device, onu)
            operation = op.operation
            if operation == "update_description":
                new_value = parsed["description"]
                old_value = onu.description
                try:
                    active_writer.set_description(new_value)
                    actual = active_writer.get_description()
                except SnmpWriteTimeout as exc:
                    final_status, final_error = "unknown", f"SET 超时，结果未知（未重试）：{exc}"
                except SnmpWriteError as exc:
                    final_status, final_error = "failed", f"SET 失败：{exc}"
                except Exception as exc:  # noqa: BLE001
                    final_status, final_error = "unknown", f"SET 异常，结果未知：{type(exc).__name__}: {exc}"
                else:
                    if actual == new_value:
                        final_status = "success"
                        readback.update({"previous_description": old_value, "description": actual})
                        _apply_success_to_local_onu(db, device, onu, operation, parsed)
                    else:
                        final_status = "failed"
                        final_error = f"回读描述不一致：期望 {new_value!r}，实际 {actual!r}"
                        readback.update({"description": actual})
            elif operation in {"reset", "reregister"}:
                try:
                    if operation == "reset":
                        active_writer.reset()
                    else:
                        active_writer.reregister()
                except SnmpWriteTimeout as exc:
                    final_status, final_error = "unknown", f"SET 超时，结果未知（未重试）：{exc}"
                except SnmpWriteError as exc:
                    final_status, final_error = "failed", f"SET 失败：{exc}"
                except Exception as exc:  # noqa: BLE001
                    final_status, final_error = "unknown", f"SET 异常，结果未知：{type(exc).__name__}: {exc}"
                else:
                    ok, obs, err = _wait_online(
                        active_writer,
                        poll_interval=poll_interval,
                        timeout=recovery_timeout,
                        require_offline=True,
                    )
                    readback["observations"] = obs
                    if ok:
                        final_status = "success"
                        _apply_success_to_local_onu(db, device, onu, operation, parsed)
                    else:
                        final_status, final_error = "unknown", f"SET 已接受，但{err}；未重试，请人工核对"
            elif operation in {"activate", "deactivate"}:
                try:
                    if operation == "activate":
                        active_writer.activate()
                    else:
                        active_writer.deactivate()
                except SnmpWriteTimeout as exc:
                    final_status, final_error = "unknown", f"SET 超时，结果未知（未重试）：{exc}"
                except SnmpWriteError as exc:
                    final_status, final_error = "failed", f"SET 失败：{exc}"
                except Exception as exc:  # noqa: BLE001
                    final_status, final_error = "unknown", f"SET 异常，结果未知：{type(exc).__name__}: {exc}"
                else:
                    if operation == "activate":
                        ok, obs, err = _wait_online(
                            active_writer,
                            poll_interval=poll_interval,
                            timeout=recovery_timeout,
                            require_offline=False,
                        )
                        readback["observations"] = obs
                        if ok:
                            final_status = "success"
                            _apply_success_to_local_onu(db, device, onu, operation, parsed)
                        else:
                            final_status, final_error = "unknown", f"SET 已接受，但{err}；未重试，请人工核对"
                    else:
                        ok, obs, err = _wait_offline(
                            active_writer, poll_interval=poll_interval, timeout=deactivate_timeout
                        )
                        readback["observations"] = obs
                        if ok:
                            final_status = "success"
                            _apply_success_to_local_onu(db, device, onu, operation, parsed)
                        else:
                            final_status, final_error = "unknown", f"SET 已接受，但{err}；未重试，请人工核对"
            else:
                final_status, final_error = "failed", "不支持的写操作"
        except OnuWriteError as exc:
            final_status, final_error = "failed", str(exc)
        except Exception as exc:  # noqa: BLE001
            logger.exception("ONU write operation %s failed unexpectedly", operation_id)
            final_status, final_error = "unknown", f"执行异常，结果未知：{type(exc).__name__}: {exc}"
        if active_writer is not None:
            try:
                readback.update(
                    {k: v for k, v in _safe_readback(active_writer).items() if k not in readback}
                )
            except Exception:  # noqa: BLE001
                pass
        finished = utc_now()
        duration_ms = int((time.monotonic() - started) * 1000)
        op.status = final_status
        op.error = final_error
        op.readback_json = json.dumps(readback, ensure_ascii=False, default=str)
        op.finished_at = finished
        op.duration_ms = duration_ms
        try:
            record_audit(
                db,
                action="onu.write",
                result=final_status,
                client_ip=op.source_ip,
                username=op.requested_by,
                target=f"onu:{op.onu_id}",
                params_sanitized=json.dumps(
                    {"operation": op.operation, "params": parsed, "duration_ms": duration_ms},
                    ensure_ascii=False,
                ),
            )
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("failed to persist ONU operation %s result", operation_id)


def _thread_target(operation_id: int, device_id: int) -> None:
    try:
        execute_operation(operation_id)
    except Exception:  # noqa: BLE001
        logger.exception("ONU write background thread crashed for operation %s", operation_id)
    finally:
        _release_gate(device_id)


def start_operation_thread(operation_id: int, device_id: int) -> None:
    thread = threading.Thread(
        target=_thread_target,
        args=(operation_id, device_id),
        name=f"onu-write-{operation_id}",
        daemon=True,
    )
    thread.start()


def start_operation(
    db: Session,
    *,
    auth: Any,
    onu: Onu,
    operation: str,
    params: dict[str, Any] | None,
    confirmed: bool,
    confirm_text: str,
    password: str | None,
    idempotency_key: str,
    client_ip: str | None,
) -> tuple[OnuOperation, bool]:
    """Validate/create and start the background worker; returns (op, created)."""
    op, created = begin_operation(
        db,
        auth=auth,
        onu=onu,
        operation=operation,
        params=params,
        confirmed=confirmed,
        confirm_text=confirm_text,
        password=password,
        idempotency_key=idempotency_key,
        client_ip=client_ip,
    )
    if not created:
        return op, False
    try:
        start_operation_thread(op.id, op.device_id)
    except Exception:
        logger.exception("failed to start ONU write thread for op %s", op.id)
        op.status = "unknown"
        op.error = "后台执行线程启动失败，结果未知"
        op.finished_at = utc_now()
        db.commit()
        _release_gate(op.device_id)
    return op, created


def recover_interrupted_operations() -> int:
    """Mark pending/running operations as unknown after a service restart."""
    with SessionLocal() as db:
        rows = db.scalars(
            select(OnuOperation).where(OnuOperation.status.in_(("pending", "running")))
        ).all()
        now = utc_now()
        for op in rows:
            op.status = "unknown"
            op.error = "服务重启中断，结果未知；未重试，请回读 OLT 与 ONU 状态后人工确认"
            op.finished_at = now
            if op.started_at is not None:
                op.duration_ms = int((now - op.started_at).total_seconds() * 1000)
        if rows:
            db.commit()
            logger.warning("marked %d interrupted ONU write operation(s) as unknown", len(rows))
        return len(rows)
