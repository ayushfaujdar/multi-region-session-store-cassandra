"""Fault tolerance: region failure, failover reads/writes, recovery."""

import pytest

from app.multi_region import MultiRegionSessionRepository
from app.repository import InMemorySessionRepository, RegionUnavailable
from app.service import SessionService


@pytest.fixture
def regions():
    dc1 = InMemorySessionRepository(region="dc1")
    dc2 = InMemorySessionRepository(region="dc2")
    repo = MultiRegionSessionRepository(dc1, dc2)
    return dc1, dc2, repo, SessionService(repo, region="dc1")


def test_write_is_replicated_to_both_regions(regions):
    dc1, dc2, repo, svc = regions
    session, _ = svc.create_session("user-1")
    assert dc1.get(session.session_id) is not None
    assert dc2.get(session.session_id) is not None


def test_read_fails_over_when_primary_region_dies(regions):
    dc1, dc2, repo, svc = regions
    session, token = svc.create_session("user-1")
    dc1.available = False  # simulate dc1 outage
    fetched = svc.get_session(session.session_id, token=token)
    assert fetched.user_id == "user-1"
    assert repo.last_served_by == "dc2"


def test_write_accepted_by_surviving_region(regions):
    dc1, dc2, repo, svc = regions
    dc1.available = False
    session, token = svc.create_session("user-9")
    dc1.available = True
    # Session created during the outage is readable after recovery too
    # (in Cassandra, hinted handoff / read repair would converge dc1).
    assert dc2.get(session.session_id) is not None
    assert svc.get_session(session.session_id, token=token).user_id == "user-9"


def test_delete_replicates_to_both_regions(regions):
    dc1, dc2, repo, svc = regions
    session, _ = svc.create_session("user-1")
    svc.delete_session(session.session_id)
    assert dc1.get(session.session_id) is None
    assert dc2.get(session.session_id) is None


def test_both_regions_down_raises(regions):
    dc1, dc2, repo, svc = regions
    dc1.available = False
    dc2.available = False
    with pytest.raises(RegionUnavailable):
        svc.create_session("user-1")
