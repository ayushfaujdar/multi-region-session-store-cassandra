"""Core session behaviour: CRUD, TTL, token hashing, metadata."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models import hash_token
from app.multi_region import MultiRegionSessionRepository
from app.repository import InMemorySessionRepository, SessionNotFound
from app.service import InvalidToken, SessionService


class FakeClock:
    def __init__(self):
        self.now = datetime(2026, 12, 26, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def service(clock):
    dc1 = InMemorySessionRepository(region="dc1", clock=clock)
    dc2 = InMemorySessionRepository(region="dc2", clock=clock)
    return SessionService(MultiRegionSessionRepository(dc1, dc2),
                          region="dc1", clock=clock)


def test_create_and_get_session(service):
    session, token = service.create_session(
        "user-1", device="Pixel 8 / Chrome", ip_address="203.0.113.7")
    fetched = service.get_session(session.session_id, token=token)
    assert fetched.user_id == "user-1"
    assert fetched.device == "Pixel 8 / Chrome"
    assert fetched.ip_address == "203.0.113.7"


def test_raw_token_is_never_stored(service):
    session, token = service.create_session("user-1")
    stored = service.repo.get(session.session_id)
    assert stored.token_hash == hash_token(token)
    assert stored.token_hash != token
    assert token not in str(session.to_public_dict())


def test_wrong_token_rejected(service):
    session, _ = service.create_session("user-1")
    with pytest.raises(InvalidToken):
        service.get_session(session.session_id, token="not-the-token")


def test_ttl_expiry(service, clock):
    session, token = service.create_session("user-1", ttl_seconds=60)
    clock.advance(61)
    with pytest.raises(SessionNotFound):
        service.get_session(session.session_id, token=token)


def test_refresh_extends_expiry(service, clock):
    session, token = service.create_session("user-1", ttl_seconds=60)
    clock.advance(50)
    service.refresh_session(session.session_id, ttl_seconds=60)
    clock.advance(50)  # 100s after creation, 50s after refresh
    assert service.get_session(session.session_id, token=token) is not None


def test_update_session_data(service):
    session, _ = service.create_session("user-1", data={"cart": ["book"]})
    updated = service.update_session_data(session.session_id, {"theme": "dark"})
    assert updated.data == {"cart": ["book"], "theme": "dark"}


def test_delete_session(service):
    session, _ = service.create_session("user-1")
    assert service.delete_session(session.session_id) is True
    with pytest.raises(SessionNotFound):
        service.get_session(session.session_id)
    assert service.delete_session(session.session_id) is False


def test_list_user_sessions(service):
    service.create_session("user-1", device="phone")
    service.create_session("user-1", device="laptop")
    service.create_session("user-2", device="tablet")
    sessions = service.list_user_sessions("user-1")
    assert {s.device for s in sessions} == {"phone", "laptop"}


def test_create_requires_user_id(service):
    with pytest.raises(ValueError):
        service.create_session("")


def test_each_session_gets_unique_token(service):
    _, t1 = service.create_session("user-1")
    _, t2 = service.create_session("user-1")
    assert t1 != t2
