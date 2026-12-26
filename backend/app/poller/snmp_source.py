from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData,
    ContextData,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    UdpTransportTarget,
    get_cmd,
    walk_cmd,
)

from app.poller.base import BoardData, DeviceSnapshot, OnuData, PortData

logger = logging.getLogger(__name__)

OIDS: dict[str, Any] = yaml.safe_load(
    Path(__file__).with_name("oid_registry.yaml").read_text(encoding="utf-8")
)

_INT_MAX = 2147483647


class SnmpPollError(RuntimeError):
    pass


def _to_bytes(value: Any) -> bytes:
    if hasattr(value, "asOctets"):
        try:
            return bytes(value.asOctets())
        except Exception:
            pass
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    return str(value).encode("utf-8", "replace")


def _to_text(value: Any) -> str | None:
    if value is None:
        return None
    raw = _to_bytes(value)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("gbk", "replace")
    text = text.replace("\r", "").replace("\x00", "").strip()
    return text or None


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        text = _to_text(value)
        if text is None:
            return None
        try:
            return int(text)
        except ValueError:
            return None


def _oid_str(varbind: Any) -> str:
    try:
        oid = varbind[0].get_oid()
        if isinstance(oid, (tuple, list)):
            return ".".join(str(x) for x in oid)
        return str(oid).lstrip(".")
    except Exception:
        pass
    try:
        text = varbind.prettyPrint()
    except Exception:
        text = str(varbind)
    left = text.split(" = ", 1)[0]
    match = re.search(r"((?:\d+\.)+\d+)$", left)
    return match.group(1) if match else left


def _value(varbind: Any) -> Any:
    try:
        return varbind[1]
    except Exception:
        return None


def _parse_date_and_time(raw: bytes | None) -> datetime | None:
    if not raw or len(raw) < 8:
        return None
    year = int.from_bytes(raw[0:2], "big")
    if year < 2000 or year > 2100:
        return None
    try:
        local = datetime(year, raw[2], raw[3], raw[4], raw[5], raw[6], tzinfo=UTC)
    except ValueError:
        return None
    if len(raw) >= 11:
        direction, tz_hours, tz_minutes = raw[8], raw[9], raw[10]
        # RFC 2579 uses 1/2 for +/-; this MA5608T firmware instead returns
        # ASCII '+'/'-' (0x2b/0x2d) followed by binary hours/minutes.
        # Ignoring those bytes shifts the stored UTC by the local offset (+8h).
        if direction in (1, 2, 0x2B, 0x2D) and tz_hours < 24 and tz_minutes < 60:
            offset = timedelta(hours=tz_hours, minutes=tz_minutes)
            if direction in (1, 0x2B):
                local -= offset  # local time is ahead of UTC
            else:
                local += offset
    return local.astimezone(UTC).replace(tzinfo=None)


BOARD_STATUS = {
    2: "normal",
    3: "fault",
    7: "offline",
    8: "fault",
    9: "fault",
    13: "offline",
    14: "offline",
    15: "fault",
    16: "offline",
    17: "fault",
    18: "offline",
    19: "offline",
}

BOARD_WORK_MODE = {1: "active", 2: "standby", 3: "loadshare", 4: "backup", 255: "service"}

PON_STATUS = {1: "up", 2: "down"}
IF_ADMIN_STATUS = {1: "up", 2: "down", 3: "testing"}
ONU_STATE = {1: "online", 2: "offline"}


def _short_board_version(text: str | None) -> str | None:
    if not text:
        return None
    for pattern, prefix in (
        (r"Software\s+Version:\s*([^\r\n]+)", ""),
        (r"APP\s+Version:\s*([^\r\n]+)", "APP "),
        (r"Pcb\s+Version:\s*([^\r\n]+)", "PCB "),
        (r"PCB\s+Version:\s*([^\r\n]+)", "PCB "),
    ):
        match = re.search(pattern, text, flags=re.I)
        if match:
            return prefix + match.group(1).strip()
    compact = " ".join(text.split())
    return compact[:160] or None


class SnmpSource:
    """Read-only SNMPv2c poller for the MA5608T lab OLT.

    All OIDs live in ``oid_registry.yaml``. The source intentionally performs
    GET/GETBULK only; no SET operations exist in this module.
    """

    def __init__(
        self,
        host: str,
        port: int,
        community: str,
        *,
        timeout: float = 2.0,
        retries: int = 1,
    ) -> None:
        self.host = host
        self.port = port
        self.community = community
        self.timeout = timeout
        self.retries = retries
        self.engine: SnmpEngine | None = None
        self.auth: CommunityData | None = None
        self.target: Any = None
        self.context = ContextData()

    async def _connect(self) -> None:
        self.engine = SnmpEngine()
        self.auth = CommunityData(self.community, mpModel=1)
        self.target = await UdpTransportTarget.create(
            (self.host, self.port), timeout=self.timeout, retries=self.retries
        )

    async def _get(self, oids: list[str]) -> list[Any]:
        assert self.engine is not None and self.auth is not None and self.target is not None
        error_indication, error_status, error_index, var_binds = await get_cmd(
            self.engine,
            self.auth,
            self.target,
            self.context,
            *[ObjectType(ObjectIdentity(oid)) for oid in oids],
        )
        if error_indication:
            raise SnmpPollError(f"SNMP GET 失败: {error_indication}")
        if error_status:
            raise SnmpPollError(
                f"SNMP GET 错误: {error_status.prettyPrint()} (index {error_index})"
            )
        return list(var_binds)

    async def _walk(self, root: str, *, max_repetitions: int = 25) -> dict[str, Any]:
        assert self.engine is not None and self.auth is not None and self.target is not None
        result: dict[str, Any] = {}
        stopped = False
        # NOTE: the lab MA5608T returns repeating/non-increasing OIDs for
        # GETBULK on some tables. GETNEXT (`walk_cmd`) is slower but stable and
        # matches the behavior confirmed with the raw SNMP probe. For large
        # ONU tables this is a documented later optimization point.
        async for error_indication, error_status, error_index, var_binds in walk_cmd(
            self.engine,
            self.auth,
            self.target,
            self.context,
            ObjectType(ObjectIdentity(root)),
        ):
            if error_indication:
                raise SnmpPollError(f"SNMP WALK 失败: {error_indication}")
            if error_status:
                raise SnmpPollError(
                    f"SNMP WALK 错误: {error_status.prettyPrint()} (index {error_index})"
                )
            for var_bind in var_binds:
                oid = _oid_str(var_bind)
                if not oid.startswith(root + "."):
                    stopped = True
                    break
                result[oid] = _value(var_bind)
            if stopped:
                break
            if len(result) > 5000:
                raise SnmpPollError(f"SNMP WALK 返回行数异常（>{len(result)}）: {root}")
        return result

    async def _walk_column(self, root: str, *, optional: bool = False) -> dict[str, Any]:
        try:
            raw = await self._walk(root)
        except Exception as exc:
            if optional:
                logger.warning("optional SNMP column %s unavailable: %s", root, exc)
                return {}
            raise
        return {oid[len(root) + 1 :]: value for oid, value in raw.items() if oid.startswith(root + ".")}

    @staticmethod
    def _board_rows(board_columns: dict[str, dict[str, Any]]) -> list[BoardData]:
        by_slot: dict[int, dict[str, Any]] = {}
        for column, values in board_columns.items():
            for suffix, value in values.items():
                parts = suffix.split(".")
                if not parts or not parts[-1].isdigit():
                    continue
                slot = int(parts[-1])
                by_slot.setdefault(slot, {})[column] = value
        boards: list[BoardData] = []
        for slot, values in sorted(by_slot.items()):
            type_name = _to_text(values.get("type_name"))
            if not type_name:
                continue
            raw_status = _to_int(values.get("oper_status"))
            boards.append(
                BoardData(
                    slot=slot,
                    board_type=type_name,
                    board_desc=_to_text(values.get("desc")),
                    work_mode=BOARD_WORK_MODE.get(_to_int(values.get("work_mode")), None),
                    status=BOARD_STATUS.get(raw_status, "unknown"),
                    software_version=_short_board_version(_to_text(values.get("version"))),
                    serial=_to_text(values.get("serial")),
                    temperature_c=(
                        float(raw_temp)
                        if (raw_temp := _to_int(values.get("temperature"))) is not None
                        and 0 <= raw_temp < 200
                        else None
                    ),
                )
            )
        return boards

    @staticmethod
    def _parse_pon_name(name: str | None) -> tuple[int, int, int] | None:
        if not name:
            return None
        match = re.match(
            r"^(?:GPON|EPON|XG-PON|XGS-PON)\s+(\d+)/(\d+)/(\d+)$", name.strip(), flags=re.I
        )
        if not match:
            return None
        return int(match.group(1)), int(match.group(2)), int(match.group(3))

    async def _collect(self) -> DeviceSnapshot:
        await self._connect()
        try:
            system_oids = [OIDS["system"][key] for key in
                           ("sys_descr", "sys_object_id", "sys_uptime", "sys_name", "sys_location")]
            system = await self._get(system_oids)
            sys_descr = _to_text(_value(system[0])) if len(system) > 0 else None
            sys_object_id = _to_text(_value(system[1])) if len(system) > 1 else None
            ticks = _to_int(_value(system[2])) if len(system) > 2 else None
            sys_name = _to_text(_value(system[3])) if len(system) > 3 else None
            sys_location = _to_text(_value(system[4])) if len(system) > 4 else None

            # Boards
            board_columns: dict[str, dict[str, Any]] = {}
            for column in ("type_name", "desc", "oper_status", "work_mode", "version", "serial", "temperature"):
                board_columns[column] = await self._walk_column(OIDS["boards"][column], optional=(column == "desc"))
            boards = self._board_rows(board_columns)

            # HWMUSA-DEV-MIB: board CPU / RAM / power and frame total power.
            # These columns are optional so a different firmware does not break polling.
            musa_columns: dict[str, dict[str, Any]] = {}
            for key in ("board_cpu", "board_ram_rate", "board_power"):
                musa_columns[key] = await self._walk_column(OIDS["hwmusa"][key], optional=True)
            musa_by_slot: dict[int, dict[str, Any]] = {}
            for key, values in musa_columns.items():
                for suffix, value in values.items():
                    parts = suffix.split(".")
                    if parts and parts[-1].isdigit():
                        musa_by_slot.setdefault(int(parts[-1]), {})[key] = value

            def _percent(value: Any) -> float | None:
                number = _to_int(value)
                return float(number) if number is not None and 0 <= number <= 100 else None

            def _watts(value: Any) -> float | None:
                number = _to_int(value)
                return float(number) if number is not None and 0 <= number < 100_000 else None

            for board in boards:
                values = musa_by_slot.get(board.slot, {})
                board.cpu_percent = _percent(values.get("board_cpu"))
                board.memory_percent = _percent(values.get("board_ram_rate"))
                board.power_w = _watts(values.get("board_power"))

            frame_power_values = await self._walk_column(
                OIDS["hwmusa"]["frame_power"], optional=True
            )
            frame_power_w = next(
                (
                    watts
                    for value in frame_power_values.values()
                    if (watts := _watts(value)) is not None
                ),
                None,
            )

            # Interface name / admin status → map GPON ports to frame/slot/port.
            if_names_raw = await self._walk_column(OIDS["if_mib"]["if_name"])
            admin_raw = await self._walk_column(OIDS["if_mib"]["if_admin_status"])
            if_names = {int(index): _to_text(value) for index, value in if_names_raw.items()}
            admin_by_index = {int(index): _to_int(value) for index, value in admin_raw.items()}

            port_map: dict[int, tuple[int, int, int]] = {}
            for if_index, name in if_names.items():
                parsed = self._parse_pon_name(name)
                if parsed:
                    port_map[if_index] = parsed

            pon_status_raw = await self._walk_column(OIDS["pon"]["oper_status"])
            pon_optical_tx_raw = await self._walk_column(
                OIDS["pon"]["optical_tx"], optional=True
            )
            ports: list[PortData] = []
            for if_index, (frame, slot, port_no) in sorted(
                port_map.items(), key=lambda item: (item[1][1], item[1][2])
            ):
                raw_status = _to_int(pon_status_raw.get(str(if_index)))
                raw_tx = _to_int(pon_optical_tx_raw.get(str(if_index)))
                tx_power_dbm = (
                    round(raw_tx / 100.0, 2)
                    if raw_tx is not None and -100_000 < raw_tx < 100_000
                    else None
                )
                ports.append(
                    PortData(
                        board_slot=slot,
                        port_no=port_no,
                        name=f"{frame}/{slot}/{port_no}",
                        port_type="pon",
                        admin_status=IF_ADMIN_STATUS.get(admin_by_index.get(if_index), "unknown"),
                        oper_status=PON_STATUS.get(raw_status, "unknown"),
                        tx_power_dbm=tx_power_dbm,
                    )
                )

            # ONUs. Each table is indexed by ifIndex + ONT index.
            onu_roots = OIDS["onus"]
            onu_columns: dict[str, dict[str, Any]] = {}
            for key, root in onu_roots.items():
                onu_columns[key] = await self._walk_column(
                    root, optional=key in {"version_equipment", "control_last_down_cause"}
                )

            def split_onu_index(suffix: str) -> tuple[int, int] | None:
                parts = suffix.split(".")
                if len(parts) < 2 or not parts[-2].isdigit() or not parts[-1].isdigit():
                    return None
                return int(parts[-2]), int(parts[-1])

            # normalize column maps from raw suffix to (ifIndex, ontIndex)
            onu_cells: dict[str, dict[tuple[int, int], Any]] = {}
            for key, values in onu_columns.items():
                cells: dict[tuple[int, int], Any] = {}
                for suffix, value in values.items():
                    idx = split_onu_index(suffix)
                    if idx:
                        cells[idx] = value
                onu_cells[key] = cells
            onu_keys = sorted(set().union(*[set(cells) for cells in onu_cells.values()])) if onu_cells else []
            onus: list[OnuData] = []
            def onu_cell(key: str, if_index: int, ont_index: int) -> Any:
                return onu_cells.get(key, {}).get((if_index, ont_index))

            for if_index, ont_index in onu_keys:
                if if_index not in port_map:
                    continue
                _, slot, port_no = port_map[if_index]
                sn_bytes = (
                    _to_bytes(onu_cell("config_sn", if_index, ont_index))
                    if onu_cell("config_sn", if_index, ont_index) is not None
                    else b""
                )
                if not sn_bytes:
                    sn_bytes = (
                        _to_bytes(onu_cell("control_actual_sn", if_index, ont_index))
                        if onu_cell("control_actual_sn", if_index, ont_index) is not None
                        else b""
                    )
                sn = sn_bytes.hex().upper() if sn_bytes else f"UNKNOWN-{if_index}-{ont_index}"
                state_raw = _to_int(onu_cell("control_run_status", if_index, ont_index))
                online_state = ONU_STATE.get(state_raw, "unknown")
                last_up_value = onu_cell("control_last_up", if_index, ont_index)
                last_down_value = onu_cell("control_last_down", if_index, ont_index)
                last_up = _parse_date_and_time(
                    _to_bytes(last_up_value) if last_up_value is not None else None
                )
                last_down = _parse_date_and_time(
                    _to_bytes(last_down_value) if last_down_value is not None else None
                )
                last_state_change = (
                    last_up
                    if online_state == "online"
                    else (last_down if online_state == "offline" else None)
                )
                distance_raw = _to_int(onu_cell("control_ranging", if_index, ont_index))
                distance = distance_raw if distance_raw is not None and 0 <= distance_raw < 200_000 else None
                tx_raw = _to_int(onu_cell("optical_tx", if_index, ont_index))
                rx_raw = _to_int(onu_cell("optical_rx", if_index, ont_index))
                olt_rx_raw = _to_int(onu_cell("optical_olt_rx", if_index, ont_index))
                tx = tx_raw / 100.0 if tx_raw is not None and abs(tx_raw) < 2_000_000_000 else None
                rx = rx_raw / 100.0 if rx_raw is not None and abs(rx_raw) < 2_000_000_000 else None
                olt_rx = (
                    (olt_rx_raw - 10000.0) / 100.0
                    if olt_rx_raw is not None and abs(olt_rx_raw) < 2_000_000_000
                    else None
                )
                model = _to_text(onu_cell("version_equipment", if_index, ont_index))
                onus.append(
                    OnuData(
                        board_slot=slot,
                        port_no=port_no,
                        onu_id=ont_index,
                        sn=sn,
                        if_index=if_index,
                        online_state=online_state,
                        model=model,
                        description=_to_text(onu_cell("config_desc", if_index, ont_index)),
                        last_state_change_at=last_state_change,
                        last_up_at=last_up,
                        last_down_at=last_down,
                        last_seen_at=last_up,
                        distance_m=distance,
                        rx_dbm=rx,
                        tx_dbm=tx,
                        olt_rx_dbm=olt_rx,
                    )
                )

            active_board = next((b for b in boards if b.work_mode == "active"), None)
            firmware = (active_board.software_version if active_board else None) or next(
                (b.software_version for b in boards if b.software_version), None
            )
            temperature_values = [b.temperature_c for b in boards if b.temperature_c is not None]
            cpu_board = (
                active_board
                if active_board is not None and active_board.cpu_percent is not None
                else next((b for b in boards if b.cpu_percent is not None), None)
            )
            memory_board = (
                active_board
                if active_board is not None and active_board.memory_percent is not None
                else next((b for b in boards if b.memory_percent is not None), None)
            )
            return DeviceSnapshot(
                model=sys_name if sys_name and "MA" in sys_name.upper() else "MA5608T",
                firmware=firmware,
                serial=None,
                sys_descr=sys_descr,
                sys_object_id=sys_object_id,
                location=sys_location,
                uptime_seconds=(ticks // 100) if ticks is not None else None,
                cpu_percent=cpu_board.cpu_percent if cpu_board is not None else None,
                memory_percent=memory_board.memory_percent if memory_board is not None else None,
                temperature_c=(
                    active_board.temperature_c
                    if active_board and active_board.temperature_c is not None
                    else (max(temperature_values) if temperature_values else None)
                ),
                frame_power_w=frame_power_w,
                boards=boards,
                ports=ports,
                onus=onus,
            )
        finally:
            if self.engine is not None:
                try:
                    self.engine.close_dispatcher()
                except Exception:
                    pass

    async def collect(self) -> DeviceSnapshot:
        return await self._collect()
