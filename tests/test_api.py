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
