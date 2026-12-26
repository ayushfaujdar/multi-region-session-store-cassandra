"""Multi-region routing + failover.

In a real Cassandra cluster this job is done by the database itself:
NetworkTopologyStrategy replicates every session to both datacenters, and
the driver retries another node/DC when one is unreachable. This class
models the same behaviour over any SessionRepository pair so it can be
demonstrated and unit-tested without a live cluster:

* Writes go to the primary region and are replicated to the secondary.
  If the primary is down, the write is accepted by the secondary
  (Cassandra would do the same with LOCAL_QUORUM in the surviving DC).
* Reads try the primary first and fail over to the secondary on
  RegionUnavailable, so a whole-region outage does not log users out.
"""

from __future__ import annotations

from .models import Session
from .repository import RegionUnavailable, SessionNotFound, SessionRepository


class MultiRegionSessionRepository(SessionRepository):
    def __init__(self, primary: SessionRepository, secondary: SessionRepository):
        self.primary = primary
        self.secondary = secondary
        self.last_served_by: str | None = None  # for demo/observability

    # -- helpers ---------------------------------------------------------
    def _write_both(self, fn):
        """Apply fn to both regions; succeed if at least one accepts."""
        errors = []
        result = None
        for repo in (self.primary, self.secondary):
            try:
                result = fn(repo)
                self.last_served_by = getattr(repo, "region", None)
            except RegionUnavailable as exc:
                errors.append(exc)
        if len(errors) == 2:
            raise RegionUnavailable("both regions unavailable")
        return result

    def _read(self, fn):
        try:
            result = fn(self.primary)
            self.last_served_by = getattr(self.primary, "region", None)
            return result
        except RegionUnavailable:
            result = fn(self.secondary)  # failover read
            self.last_served_by = getattr(self.secondary, "region", None)
            return result

    # -- interface -------------------------------------------------------
    def create(self, session: Session, ttl_seconds: int) -> Session:
        return self._write_both(lambda r: r.create(session, ttl_seconds))

    def get(self, session_id: str) -> Session | None:
        # A miss in the primary can mean the write was accepted by the
        # secondary during an outage and has not converged yet, so check
        # the secondary before declaring the session gone (read repair
        # does this convergence automatically in Cassandra).
        result = self._read(lambda r: r.get(session_id))
        if result is None:
            try:
                result = self.secondary.get(session_id)
                if result is not None:
                    self.last_served_by = getattr(self.secondary, "region", None)
            except RegionUnavailable:
                pass
        return result

    def update_data(self, session_id: str, data: dict) -> Session:
        return self._write_both(lambda r: r.update_data(session_id, data))

    def touch(self, session_id: str, ttl_seconds: int) -> Session:
        return self._write_both(lambda r: r.touch(session_id, ttl_seconds))

    def delete(self, session_id: str) -> bool:
        return self._write_both(lambda r: r.delete(session_id))

    def list_by_user(self, user_id: str) -> list[Session]:
        return self._read(lambda r: r.list_by_user(user_id))
