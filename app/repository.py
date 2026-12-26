"""Repository interface + in-memory implementation.

The service layer only talks to this interface, so the exact same code runs
against Apache Cassandra in production (see cassandra_repository.py) and
against the in-memory store in tests / local demo mode. TTL expiry is
enforced here the same way Cassandra's native TTL enforces it there:
an expired session behaves as if it does not exist.
"""

from __future__ import annotations

import copy
import threading
from abc import ABC, abstractmethod
from datetime import timedelta

from .models import Session, utcnow


class SessionNotFound(Exception):
    pass


class RegionUnavailable(Exception):
    """Raised when a (simulated or real) region cannot serve a request."""


class SessionRepository(ABC):
    @abstractmethod
    def create(self, session: Session, ttl_seconds: int) -> Session: ...

    @abstractmethod
    def get(self, session_id: str) -> Session | None: ...

    @abstractmethod
    def update_data(self, session_id: str, data: dict) -> Session: ...

    @abstractmethod
    def touch(self, session_id: str, ttl_seconds: int) -> Session:
        """Refresh expiry (sliding expiration)."""

    @abstractmethod
    def delete(self, session_id: str) -> bool: ...

    @abstractmethod
    def list_by_user(self, user_id: str) -> list[Session]: ...


class InMemorySessionRepository(SessionRepository):
    """Thread-safe in-memory store with TTL semantics.

    `clock` is injectable so tests can travel in time instead of sleeping.
    `available=False` simulates a region outage for the failover demo/tests.
    """

    def __init__(self, region: str = "dc1", clock=utcnow):
        self.region = region
        self.clock = clock
        self.available = True
        self._store: dict[str, Session] = {}
        self._lock = threading.Lock()

    def _check_available(self):
        if not self.available:
            raise RegionUnavailable(f"region {self.region} is unavailable")

    def _live(self, session: Session | None) -> Session | None:
        if session is None:
            return None
        if session.is_expired(self.clock()):
            self._store.pop(session.session_id, None)
            return None
        return copy.deepcopy(session)

    def create(self, session, ttl_seconds):
        self._check_available()
        with self._lock:
            self._store[session.session_id] = copy.deepcopy(session)
        return copy.deepcopy(session)

    def get(self, session_id):
        self._check_available()
        with self._lock:
            return self._live(self._store.get(session_id))

    def update_data(self, session_id, data):
        self._check_available()
        with self._lock:
            session = self._live(self._store.get(session_id))
            if session is None:
                raise SessionNotFound(session_id)
            session.data.update(data)
            self._store[session_id] = copy.deepcopy(session)
            return copy.deepcopy(session)

    def touch(self, session_id, ttl_seconds):
        self._check_available()
        with self._lock:
            session = self._live(self._store.get(session_id))
            if session is None:
                raise SessionNotFound(session_id)
            session.expires_at = self.clock() + timedelta(seconds=ttl_seconds)
            self._store[session_id] = copy.deepcopy(session)
            return copy.deepcopy(session)

    def delete(self, session_id):
        self._check_available()
        with self._lock:
            return self._store.pop(session_id, None) is not None

    def list_by_user(self, user_id):
        self._check_available()
        with self._lock:
            return [
                s for s in (self._live(s) for s in list(self._store.values()))
                if s is not None and s.user_id == user_id
            ]

    # -- dashboard helpers (bypass availability so counts stay visible) --
    def list_all(self) -> list[Session]:
        with self._lock:
            return [x for x in (self._live(v) for v in list(self._store.values()))
                    if x is not None]

    def count_live(self) -> int:
        return len(self.list_all())
