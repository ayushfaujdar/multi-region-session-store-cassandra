"""HTTP API behaviour via Flask test client (in-memory regions)."""

import pytest

from app.api import create_app
from app.multi_region import MultiRegionSessionRepository
from app.repository import InMemorySessionRepository
from app.service import SessionService


@pytest.fixture
def client():
    dc1 = InMemorySessionRepository(region="dc1")
    dc2 = InMemorySessionRepository(region="dc2")
    svc = SessionService(MultiRegionSessionRepository(dc1, dc2))
    app = create_app(svc)
    app.config["TESTING"] = True
    return app.test_client()


def test_health(client):
    assert client.get("/health").get_json()["status"] == "ok"


def test_full_session_lifecycle(client):
    created = client.post("/sessions", json={
        "user_id": "user-1", "device": "laptop",
        "ip_address": "198.51.100.4", "data": {"cart": []},
    })
    assert created.status_code == 201
    body = created.get_json()
    sid, token = body["session_id"], body["token"]
    assert "token_hash" not in body

    got = client.get(f"/sessions/{sid}", headers={"X-Session-Token": token})
    assert got.status_code == 200
    assert got.get_json()["device"] == "laptop"

    bad = client.get(f"/sessions/{sid}", headers={"X-Session-Token": "wrong"})
    assert bad.status_code == 401

    patched = client.patch(f"/sessions/{sid}", json={"data": {"theme": "dark"}})
    assert patched.get_json()["data"]["theme"] == "dark"

    refreshed = client.post(f"/sessions/{sid}/refresh", json={"ttl_seconds": 7200})
    assert refreshed.status_code == 200

    listed = client.get("/users/user-1/sessions").get_json()
    assert [s["session_id"] for s in listed] == [sid]

    assert client.delete(f"/sessions/{sid}").status_code == 200
    assert client.get(f"/sessions/{sid}").status_code == 404


def test_create_without_user_id_is_400(client):
    assert client.post("/sessions", json={}).status_code == 400


def test_unknown_session_is_404(client):
    assert client.get("/sessions/does-not-exist").status_code == 404


def test_dashboard_and_region_failover(client):
    page = client.get("/")
    assert page.status_code == 200
    assert b"INT312" in page.data and b"12417634" in page.data

    created = client.post("/sessions", json={"user_id": "u1"})
    assert created.get_json()["served_by"] == "dc1"
    sid = created.get_json()["session_id"]

    assert client.post("/regions/dc1/kill").status_code == 200
    status = client.get("/regions/status").get_json()
    assert status["regions"]["dc1"]["available"] is False
    assert status["regions"]["dc2"]["sessions"] == 1

    # Existing session still readable, now served by dc2.
    got = client.get(f"/sessions/{sid}")
    assert got.status_code == 200
    assert got.get_json()["served_by"] == "dc2"

    # New login during outage is accepted by dc2.
    created2 = client.post("/sessions", json={"user_id": "u2"})
    assert created2.status_code == 201
    assert created2.get_json()["served_by"] == "dc2"

    listed = client.get("/sessions").get_json()
    assert {s["user_id"] for s in listed} == {"u1", "u2"}

    assert client.post("/regions/dc1/restore").status_code == 200
    assert client.get("/regions/status").get_json()["failovers_served"] >= 2
    assert client.post("/regions/nope/kill").status_code == 404
