from __future__ import annotations

import math
from datetime import datetime, timedelta

from app.poller.base import BoardData, DeviceSnapshot, OnuData, PortData

LOCATIONS = [
    "办公楼-3F-东区",
    "办公楼-3F-西区",
    "宿舍楼-2F",
    "实验楼-1F",
    "门卫室",
    "仓库",
    "营业厅-1F",
    "食堂",
]

ONU_MODELS = ["HG8310M", "HG8546M", "HG8245H", "HG8010H"]

_OFFLINE_KEYS = {(2, 2), (4, 3), (7, 1)}


class MockSource:
    """A deterministic, realistic MA5608T demo fixture with small optical drift.

    The topology mirrors the real lab OLT: one H806GPBD in slot 1, an active
    H801MCUD in slot 3, a failed standby MCUD in slot 2 and an H801MPWC in
    slot 4.  Port 6 is down; ports 0-5 and 7 carry 4 ONUs each.
    """

    def collect(self, now: datetime) -> DeviceSnapshot:
        t = now.timestamp()
        # Anchor generated state-change times to the start of the UTC day so
        # the fixture stays stable across 15-second polls (events must match
        # the "last state change" field shown in the drawer).
        anchor = now.replace(hour=0, minute=0, second=0, microsecond=0)
        boards = [
            BoardData(slot=0, status="empty"),
            BoardData(
                slot=1,
                board_type="H806GPBD",
                board_desc="8 口 GPON 业务板",
                work_mode="service",
                status="normal",
                software_version="H806GPBD V1.0",
                serial="MOCK-GPBD-0001",
                temperature_c=42.1,
                cpu_percent=13.0,
                memory_percent=31.0,
                power_w=46.0,
            ),
            BoardData(
                slot=2,
                board_type="H801MCUD",
                board_desc="主控板（备用，离线）",
                work_mode="standby",
                status="offline",
                software_version="MA5600V800R018C00",
                serial="MOCK-MCUD-0002",
            ),
            BoardData(
                slot=3,
                board_type="H801MCUD",
                board_desc="主控板（主用）",
                work_mode="active",
                status="normal",
                software_version="MA5600V800R018C00",
                serial="MOCK-MCUD-0003",
                temperature_c=44.8,
                cpu_percent=11.0,
                memory_percent=35.0,
                power_w=26.0,
            ),
            BoardData(
                slot=4,
                board_type="H801MPWC",
                board_desc="直流电源板",
                work_mode="service",
                status="normal",
                software_version="H801MPWC V1.0",
                serial="MOCK-PWR-0004",
                temperature_c=37.6,
                power_w=3.0,
            ),
            BoardData(slot=5, status="empty"),
        ]

        ports: list[PortData] = []
        onus: list[OnuData] = []
        for port_no in range(8):
            down = port_no == 6
            ports.append(
                PortData(
                    board_slot=1,
                    port_no=port_no,
                    name=f"0/1/{port_no}",
                    port_type="pon",
                    admin_status="up",
                    oper_status="down" if down else "up",
                    tx_power_dbm=None if down else round(5.3 + 0.04 * port_no, 2),
                )
            )
            if down:
                continue
            for onu_id in range(1, 5):
                key = (port_no, onu_id)
                offline = key in _OFFLINE_KEYS
                seed = port_no * 100 + onu_id
                phase = t / 48.0 + seed * 0.37
                model = ONU_MODELS[(port_no + onu_id) % len(ONU_MODELS)]
                if offline:
                    rx = tx = olt_rx = distance = None
                    state_change = anchor - timedelta(
                        hours=2 + (seed % 5), minutes=11 + (seed % 37)
                    )
                    last_seen = state_change - timedelta(
                        minutes=4 + (seed % 31)
                    )
                else:
                    rx = round(-19.4 - (seed % 7) * 0.62 + 0.55 * math.sin(phase), 2)
                    tx = round(2.35 + (seed % 5) * 0.19 + 0.12 * math.sin(phase + 1), 2)
                    olt_rx = round(-22.1 - (seed % 6) * 0.71 + 0.45 * math.sin(phase + 2), 2)
                    distance = 620 + (seed * 173) % 9300
                    state_change = anchor - timedelta(
                        days=1 + (seed % 9), hours=seed % 11, minutes=seed % 47
                    )
                    last_seen = now
                onus.append(
                    OnuData(
                        board_slot=1,
                        port_no=port_no,
                        onu_id=onu_id,
                        sn=f"48575443{seed + 0x1000:08X}",
                        if_index=4194312192 + port_no,
                        online_state="offline" if offline else "online",
                        model=model,
                        description=f"{LOCATIONS[port_no]}-{onu_id:02d}",
                        last_state_change_at=state_change,
                        last_up_at=state_change if not offline else None,
                        last_seen_at=last_seen,
                        distance_m=distance,
                        rx_dbm=rx,
                        tx_dbm=tx,
                        olt_rx_dbm=olt_rx,
                    )
                )

        return DeviceSnapshot(
            model="MA5608T",
            firmware="MA5600V800R018C00 (SPC220)",
            serial="MOCK-8T-0001",
            sys_descr="Huawei Integrated Access Software",
            sys_object_id="1.3.6.1.4.1.2011.2.248",
            location="Shenzhen China",
            uptime_seconds=3 * 86400 + 4 * 3600 + int(t) % 3600,
            cpu_percent=round(27 + 4 * math.sin(t / 95), 1),
            memory_percent=round(43 + 2 * math.sin(t / 130), 1),
            temperature_c=round(41 + 0.6 * math.sin(t / 110), 1),
            frame_power_w=114.0,
            boards=boards,
            ports=ports,
            onus=onus,
        )
