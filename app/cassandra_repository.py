"""Apache Cassandra implementation of SessionRepository.

Design points (also explained in README/report):

* Keyspace uses NetworkTopologyStrategy with replication factor 2 in each
  of dc1 and dc2 (see schema.cql), so every session exists in both
  regions and the loss of one region loses no sessions.
* Writes/reads use LOCAL_QUORUM: a majority of replicas *in the local
  datacenter* must acknowledge. This keeps latency low (no cross-region
  round trip on the hot path) while still surviving a node failure.
  Replication to the other DC happens asynchronously in the background.
* If the local DC is unreachable, the driver is configured with a
  DCAwareRoundRobinPolicy + retry policy so requests fail over to dc2;
  the service then reads/writes there at LOCAL_QUORUM of that DC.
* All queries are prepared statements (parsed once, bound parameters,
  no string interpolation -> no CQL injection).
* Expiry uses Cassandra's native per-row TTL (USING TTL), so expired
  sessions are removed by compaction, not by application cron jobs.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import timezone

from .models import Session
from .repository import SessionNotFound, SessionRepository

try:
    from cassandra import ConsistencyLevel
    from cassandra.cluster import Cluster
    from cassandra.policies import DCAwareRoundRobinPolicy, RetryPolicy
    from cassandra.query import SimpleStatement
except ImportError:  # driver optional for local/test mode
    Cluster = None


class CassandraSessionRepository(SessionRepository):
    def __init__(self, contact_points=None, local_dc="dc1",
                 keyspace="session_store"):
        if Cluster is None:
            raise RuntimeError(
                "cassandra-driver is not installed; "
                "pip install cassandra-driver or use in-memory mode"
            )
        contact_points = contact_points or os.getenv(
            "CASSANDRA_CONTACT_POINTS", "127.0.0.1").split(",")
        self.local_dc = local_dc
        policy = DCAwareRoundRobinPolicy(local_dc=local_dc, used_hosts_per_remote_dc=2)
        self.cluster = Cluster(
            contact_points,
            load_balancing_policy=policy,
            default_retry_policy=RetryPolicy(),
        )
        self.session = self.cluster.connect(keyspace)
        self._prepare()

    def _prepare(self):
        s = self.session
        self.q_insert = s.prepare(
            "INSERT INTO sessions_by_id (session_id, user_id, token_hash, "
            "device, ip_address, region, data, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) USING TTL ?"
        )
        self.q_insert_by_user = s.prepare(
            "INSERT INTO sessions_by_user (user_id, session_id, device, "
            "ip_address, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?) "
            "USING TTL ?"
        )
        self.q_get = s.prepare(
            "SELECT session_id, user_id, token_hash, device, ip_address, "
            "region, data, created_at, expires_at FROM sessions_by_id "
            "WHERE session_id = ?"
        )
        self.q_update_data = s.prepare(
            "UPDATE sessions_by_id USING TTL ? SET data = ? WHERE session_id = ?"
        )
        self.q_delete = s.prepare(
            "DELETE FROM sessions_by_id WHERE session_id = ?"
        )
        self.q_delete_by_user = s.prepare(
            "DELETE FROM sessions_by_user WHERE user_id = ? AND session_id = ?"
        )
        self.q_list_by_user = s.prepare(
            "SELECT session_id, device, ip_address, created_at, expires_at "
            "FROM sessions_by_user WHERE user_id = ?"
        )
        for stmt in (self.q_insert, self.q_insert_by_user, self.q_get,
                     self.q_update_data, self.q_delete,
                     self.q_delete_by_user, self.q_list_by_user):
            stmt.consistency_level = ConsistencyLevel.LOCAL_QUORUM

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _row_to_session(row) -> Session:
        return Session(
            session_id=str(row.session_id),
            user_id=row.user_id,
            token_hash=row.token_hash,
            device=row.device or "unknown",
            ip_address=row.ip_address or "unknown",
            region=row.region or "dc1",
            data=json.loads(row.data or "{}"),
            created_at=row.created_at.replace(tzinfo=timezone.utc),
            expires_at=row.expires_at.replace(tzinfo=timezone.utc),
        )

    # -- interface -------------------------------------------------------
    def create(self, session, ttl_seconds):
        sid = uuid.UUID(session.session_id)
        self.session.execute(self.q_insert, (
            sid, session.user_id, session.token_hash, session.device,
            session.ip_address, session.region, json.dumps(session.data),
            session.created_at, session.expires_at, ttl_seconds,
        ))
        self.session.execute(self.q_insert_by_user, (
            session.user_id, sid, session.device, session.ip_address,
            session.created_at, session.expires_at, ttl_seconds,
        ))
        return session

    def get(self, session_id):
        row = self.session.execute(
            self.q_get, (uuid.UUID(session_id),)).one()
        if row is None:
            return None
        session = self._row_to_session(row)
        return None if session.is_expired() else session

    def update_data(self, session_id, data):
        session = self.get(session_id)
        if session is None:
            raise SessionNotFound(session_id)
        session.data.update(data)
        remaining = max(1, int((session.expires_at - session.created_at).total_seconds()))
        self.session.execute(self.q_update_data, (
            remaining, json.dumps(session.data), uuid.UUID(session_id)))
        return session

    def touch(self, session_id, ttl_seconds):
        session = self.get(session_id)
        if session is None:
            raise SessionNotFound(session_id)
        # Re-insert with a fresh TTL = sliding expiration.
        from datetime import timedelta
        from .models import utcnow
        session.expires_at = utcnow() + timedelta(seconds=ttl_seconds)
        return self.create(session, ttl_seconds)

    def delete(self, session_id):
        session = self.get(session_id)
        if session is None:
            return False
        sid = uuid.UUID(session_id)
        self.session.execute(self.q_delete, (sid,))
        self.session.execute(self.q_delete_by_user, (session.user_id, sid))
        return True

    def list_by_user(self, user_id):
        rows = self.session.execute(self.q_list_by_user, (user_id,))
        sessions = []
        for row in rows:
            full = self.get(str(row.session_id))
            if full is not None:
                sessions.append(full)
        return sessions

    def close(self):
        self.cluster.shutdown()
