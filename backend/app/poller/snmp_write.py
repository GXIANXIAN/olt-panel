"""Minimal SNMPv2c SET/GET client for the four verified phase-3 ONU operations.

This module uses only the Python standard library. SET is deliberately sent
exactly once per call: the caller must not blindly retry on timeout. The OIDs
here are limited to the operations verified on the lab MA5608T in the phase-3
maintenance window (description, reset, active, re-register, run-status).

No delete/unbind, re-discovery, template binding, or provisioning is exposed.
"""
from __future__ import annotations

import secrets
import socket
from dataclasses import dataclass
from typing import Any

_ERRORS = {
    0: "noError",
    1: "tooBig",
    2: "noSuchName",
    3: "badValue",
    4: "readOnly",
    5: "genErr",
    6: "noAccess",
    7: "wrongType",
    8: "wrongLength",
    9: "wrongEncoding",
    10: "wrongValue",
    11: "noCreation",
    12: "inconsistentValue",
    13: "resourceUnavailable",
    14: "commitFailed",
    15: "authorizationError",
    16: "notWritable",
    17: "inconsistentName",
}

ONU_DESCRIPTION_BASE = "1.3.6.1.4.1.2011.6.128.1.1.2.43.1.9"
ONU_ENTRY_STATUS_BASE = "1.3.6.1.4.1.2011.6.128.1.1.2.43.1.10"
ONU_ACTIVE_BASE = "1.3.6.1.4.1.2011.6.128.1.1.2.46.1.1"
ONU_RESET_BASE = "1.3.6.1.4.1.2011.6.128.1.1.2.46.1.2"
ONU_REREGISTER_BASE = "1.3.6.1.4.1.2011.6.128.1.1.2.46.1.3"
ONU_RUN_STATUS_BASE = "1.3.6.1.4.1.2011.6.128.1.1.2.46.1.15"


class SnmpWriteError(RuntimeError):
    """The OLT answered a SET with an error-status or an invalid response."""


class SnmpWriteTimeout(SnmpWriteError):
    """No SNMP SET response arrived; the result is unknown."""


def _enc_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _tlv(tag: int, body: bytes) -> bytes:
    return bytes([tag]) + _enc_len(len(body)) + body


def _enc_int(n: int) -> bytes:
    if n == 0:
        return _tlv(0x02, b"\x00")
    raw = n.to_bytes((n.bit_length() + 8) // 8, "big", signed=True)
    while len(raw) > 1 and (
        (raw[0] == 0x00 and not (raw[1] & 0x80))
        or (raw[0] == 0xFF and (raw[1] & 0x80))
    ):
        raw = raw[1:]
    return _tlv(0x02, raw)


def _enc_oid(dotted: str) -> bytes:
    parts = [int(x) for x in dotted.strip(".").split(".")]
    if len(parts) < 2:
        raise ValueError("OID must have at least two arcs")
    body = bytes([40 * parts[0] + parts[1]])
    for value in parts[2:]:
        if value == 0:
            body += b"\x00"
            continue
        chunks = []
        while value:
            chunks.append(value & 0x7F)
            value >>= 7
        for index, chunk in enumerate(reversed(chunks)):
            more = index < len(chunks) - 1
            body += bytes([chunk | (0x80 if more else 0)])
    return _tlv(0x06, body)


def _read_tlv(data: bytes, offset: int = 0) -> tuple[int, bytes, int]:
    if offset + 2 > len(data):
        raise ValueError("truncated TLV")
    tag = data[offset]
    length = data[offset + 1]
    pos = offset + 2
    if length & 0x80:
        n = length & 0x7F
        if n == 0 or pos + n > len(data):
            raise ValueError("unsupported/truncated BER length")
        length = int.from_bytes(data[pos : pos + n], "big")
        pos += n
    end = pos + length
    if end > len(data):
        raise ValueError("TLV length exceeds packet")
    return tag, data[pos:end], end


def _decode_oid(body: bytes) -> str:
    if not body:
        raise ValueError("empty OID")
    first = body[0]
    parts = [first // 40, first % 40]
    i = 1
    while i < len(body):
        value = 0
        while True:
            if i >= len(body):
                raise ValueError("bad OID continuation")
            b = body[i]
            i += 1
            value = (value << 7) | (b & 0x7F)
            if not (b & 0x80):
                break
        parts.append(value)
    return ".".join(str(p) for p in parts)


def _decode_value(tag: int, body: bytes) -> Any:
    if tag == 0x04:
        for enc in ("utf-8", "latin-1"):
            try:
                return body.decode(enc).rstrip("\x00")
            except UnicodeDecodeError:
                continue
        return body
    if tag == 0x06:
        return _decode_oid(body)
    if tag in (0x02, 0x43, 0x41):
        return int.from_bytes(body, "big", signed=(tag == 0x02))
    if tag == 0x05:
        return None
    if tag in (0x80, 0x81, 0x82):
        return None
    return body.hex()


def _build_request(
    community: str,
    oid: str,
    value_tag: int,
    value_body: bytes,
    request_id: int,
    *,
    pdu_tag: int = 0xA3,
) -> bytes:
    varbind = _tlv(0x30, _enc_oid(oid) + _tlv(value_tag, value_body))
    pdu_body = _enc_int(request_id) + _enc_int(0) + _enc_int(0) + _tlv(0x30, varbind)
    pdu = _tlv(pdu_tag, pdu_body)
    return _tlv(0x30, _enc_int(1) + _tlv(0x04, community.encode("ascii")) + pdu)


def _parse_response(
    data: bytes, request_id: int, *, expect_set: bool
) -> tuple[int, int, list[tuple[str, Any]]]:
    tag, msg, _ = _read_tlv(data, 0)
    if tag != 0x30:
        raise SnmpWriteError("not an SNMP sequence")
    vtag, vbody, rest = _read_tlv(msg, 0)
    if vtag != 0x02 or int.from_bytes(vbody, "big") != 1:
        raise SnmpWriteError("not an SNMPv2c response")
    ctag, _cbody, rest = _read_tlv(msg, rest)
    if ctag != 0x04:
        raise SnmpWriteError("missing community in response")
    ptag, pdu, _ = _read_tlv(msg, rest)
    if ptag not in (0xA2, 0xA3):
        raise SnmpWriteError(f"unexpected PDU tag 0x{ptag:02x}")
    rtag, rbody, rest = _read_tlv(pdu, 0)
    if rtag != 0x02 or int.from_bytes(rbody, "big", signed=True) != request_id:
        raise SnmpWriteError("request-id mismatch")
    _etag, ebody, rest = _read_tlv(pdu, rest)
    _itag, ibody, rest = _read_tlv(pdu, rest)
    err = int.from_bytes(ebody, "big", signed=True)
    idx = int.from_bytes(ibody, "big", signed=True)
    vb_tag, vbl, _ = _read_tlv(pdu, rest)
    if vb_tag != 0x30:
        raise SnmpWriteError("missing varbind list")
    varbinds: list[tuple[str, Any]] = []
    i = 0
    while i < len(vbl):
        one, vb, i = _read_tlv(vbl, i)
        if one != 0x30:
            raise SnmpWriteError("bad varbind")
        otag, obody, vrest = _read_tlv(vb, 0)
        vtag2, vbody2, _ = _read_tlv(vb, vrest)
        varbinds.append((_decode_oid(obody), _decode_value(vtag2, vbody2)))
    if expect_set and err == 0 and not varbinds:
        raise SnmpWriteError("SET response had no varbinds")
    return err, idx, varbinds


def snmp_set(
    host: str,
    port: int,
    community: str,
    oid: str,
    *,
    integer: int | None = None,
    text: str | None = None,
    timeout: float = 3.0,
) -> tuple[str, Any]:
    """Send exactly one SET request. Raise SnmpWriteTimeout on no response."""
    if (integer is None) == (text is None):
        raise ValueError("specify exactly one of integer/text")
    if text is not None:
        value_tag, value_body = 0x04, text.encode("utf-8")
    else:
        assert integer is not None
        encoded = _enc_int(int(integer))
        _, value_body, _ = _read_tlv(encoded, 0)
        value_tag = 0x02
    request_id = secrets.randbelow(0x7FFFFFFF) + 1
    packet = _build_request(community, oid, value_tag, value_body, request_id)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.connect((host, port))
        sock.send(packet)
        data, _addr = sock.recvfrom(65535)
    except TimeoutError as exc:
        raise SnmpWriteTimeout(f"SNMP SET timeout after {timeout:.1f}s") from exc
    except OSError as exc:
        raise SnmpWriteError(f"SNMP SET socket error: {exc}") from exc
    finally:
        sock.close()
    err, idx, varbinds = _parse_response(data, request_id, expect_set=True)
    if err != 0:
        label = _ERRORS.get(err, "vendor/non-standard error")
        raise SnmpWriteError(f"OLT rejected SET: error-status={err} ({label}), error-index={idx}")
    if not varbinds:
        raise SnmpWriteError("empty SET response")
    return varbinds[0]


def snmp_get(
    host: str,
    port: int,
    community: str,
    oid: str,
    *,
    timeout: float = 3.0,
    attempts: int = 2,
) -> Any:
    """Read one OID, retrying only the idempotent GET on timeout."""
    request_id = secrets.randbelow(0x7FFFFFFF) + 1
    packet = _build_request(community, oid, 0x05, b"", request_id, pdu_tag=0xA0)
    last_error: Exception | None = None
    for _ in range(max(1, attempts)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        try:
            sock.connect((host, port))
            sock.send(packet)
            data, _addr = sock.recvfrom(65535)
        except TimeoutError as exc:
            last_error = exc
            continue
        except OSError as exc:
            last_error = exc
            continue
        finally:
            sock.close()
        err, idx, varbinds = _parse_response(data, request_id, expect_set=False)
        if err != 0:
            raise SnmpWriteError(f"OLT GET failed: error-status={err}, error-index={idx}")
        return varbinds[0][1] if varbinds else None
    raise SnmpWriteTimeout(f"SNMP GET timeout after {attempts} attempts: {last_error}")


@dataclass(slots=True)
class SnmpOnuWriter:
    """Writer bound to one device; methods send one SET and expose readback."""

    host: str
    port: int
    community: str
    if_index: int
    ont_index: int
    timeout: float = 3.0

    def _oid(self, base: str) -> str:
        return f"{base}.{self.if_index}.{self.ont_index}"

    def get_run_status(self) -> int | None:
        value = snmp_get(self.host, self.port, self.community, self._oid(ONU_RUN_STATUS_BASE), timeout=self.timeout)
        return int(value) if value is not None else None

    def get_description(self) -> str | None:
        value = snmp_get(self.host, self.port, self.community, self._oid(ONU_DESCRIPTION_BASE), timeout=self.timeout)
        return value if isinstance(value, str) else None

    def get_active(self) -> int | None:
        value = snmp_get(self.host, self.port, self.community, self._oid(ONU_ACTIVE_BASE), timeout=self.timeout)
        return int(value) if value is not None else None

    def get_entry_status(self) -> int | None:
        value = snmp_get(self.host, self.port, self.community, self._oid(ONU_ENTRY_STATUS_BASE), timeout=self.timeout)
        return int(value) if value is not None else None

    def set_description(self, value: str) -> None:
        snmp_set(self.host, self.port, self.community, self._oid(ONU_DESCRIPTION_BASE), text=value, timeout=self.timeout)

    def reset(self) -> None:
        snmp_set(self.host, self.port, self.community, self._oid(ONU_RESET_BASE), integer=1, timeout=self.timeout)

    def deactivate(self) -> None:
        snmp_set(self.host, self.port, self.community, self._oid(ONU_ACTIVE_BASE), integer=2, timeout=self.timeout)

    def activate(self) -> None:
        snmp_set(self.host, self.port, self.community, self._oid(ONU_ACTIVE_BASE), integer=1, timeout=self.timeout)

    def reregister(self) -> None:
        snmp_set(self.host, self.port, self.community, self._oid(ONU_REREGISTER_BASE), integer=1, timeout=self.timeout)
