from __future__ import annotations


def test_overview_matches_mock_fixture(admin_client):
    response = admin_client.get("/api/v1/overview")
    assert response.status_code == 200
    body = response.json()
    assert body["device"]["model"] == "MA5608T"
    assert body["device"]["status"] == "ok"
    assert body["device"]["data_stale"] is False
    assert body["device"]["last_success_at"].endswith("Z")
    summary = body["summary"]
    assert summary == {
        "slots_total": 6,
        "boards_present": 4,
        "boards_normal": 3,
        "boards_abnormal": 1,
        "pon_total": 8,
        "pon_up": 7,
        "onu_total": 28,
        "onu_online": 25,
        "onu_offline": 3,
        "onu_unknown": 0,
    }
    assert len(body["boards"]) == 6
    slot_two = next(board for board in body["boards"] if board["slot"] == 2)
    assert slot_two["status"] == "offline"
    assert len(body["ports"]) == 8
    assert body["ports"][6]["oper_status"] == "down"
    assert len(body["offline_onus"]) == 3
    assert all(onu["online_state"] == "offline" for onu in body["offline_onus"])
    serialized = response.text
    assert "community_ro" not in serialized.lower()
    assert "community_configured" in serialized


def test_boards_and_ports(admin_client):
    boards = admin_client.get("/api/v1/boards")
    assert boards.status_code == 200
    assert boards.json()["meta"]["data_stale"] is False
    assert [b["slot"] for b in boards.json()["items"]] == [0, 1, 2, 3, 4, 5]

    ports = admin_client.get("/api/v1/ports", params={"board_slot": 1})
    assert ports.status_code == 200
    items = ports.json()["items"]
    assert len(items) == 8
    down_port = next(p for p in items if p["port_no"] == 6)
    assert down_port["oper_status"] == "down"
    assert down_port["onu_total_count"] == 0


def test_onus_filters_and_pagination(admin_client):
    first = admin_client.get("/api/v1/onus", params={"page_size": 5})
    assert first.status_code == 200
    body = first.json()
    assert body["total"] == 28
    assert len(body["items"]) == 5
    assert body["page"] == 1
    assert body["meta"]["last_success_at"].endswith("Z")

    offline = admin_client.get("/api/v1/onus", params={"online_state": "offline"})
    assert offline.status_code == 200
    assert offline.json()["total"] == 3
    assert all(row["online_state"] == "offline" for row in offline.json()["items"])

    port_zero = admin_client.get("/api/v1/onus", params={"board_slot": 1, "port_no": 0})
    assert port_zero.json()["total"] == 4

    search = admin_client.get("/api/v1/onus", params={"q": "48575443"})
    assert search.json()["total"] == 28

    sorted_by_rx = admin_client.get("/api/v1/onus", params={"sort": "rx", "order": "asc", "page_size": 100})
    rx_values = [row["rx_dbm"] for row in sorted_by_rx.json()["items"] if row["rx_dbm"] is not None]
    assert rx_values == sorted(rx_values)

    too_big = admin_client.get("/api/v1/onus", params={"page_size": 101})
    assert too_big.status_code == 422


def test_onu_detail_contains_events(admin_client):
    listing = admin_client.get("/api/v1/onus", params={"page_size": 1}).json()
    onu_id = listing["items"][0]["id"]
    detail = admin_client.get(f"/api/v1/onus/{onu_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == onu_id
    assert isinstance(body["events"], list)
    assert len(body["events"]) >= 1
    assert body["events"][0]["to_state"] == body["online_state"]
    assert body["events"][0]["changed_at"] == body["last_state_change_at"]
    assert detail.json()["last_state_change_at"] is not None

    missing = admin_client.get("/api/v1/onus/999999")
    assert missing.status_code == 404
    assert missing.json()["code"] == "not_found"


def test_onus_requires_login(client):
    response = client.get("/api/v1/onus")
    assert response.status_code == 401
