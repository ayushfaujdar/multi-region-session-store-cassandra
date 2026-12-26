-- Multi-Region Fault-Tolerant User Session Store — Cassandra schema
-- INT312 Big Data Fundamentals (ETP project)
--
-- NetworkTopologyStrategy with RF=2 in EACH datacenter: every session is
-- stored on 2 nodes in dc1 AND 2 nodes in dc2. Losing a whole region
-- still leaves 2 copies, so no user is logged out by a region failure.

CREATE KEYSPACE IF NOT EXISTS session_store
WITH replication = {
    'class': 'NetworkTopologyStrategy',
    'dc1': 2,
    'dc2': 2
}
AND durable_writes = true;

USE session_store;

-- Primary lookup: by session_id (the hot path on every request).
-- data is a JSON string for flexible session attributes (cart, prefs...).
-- Only the SHA-256 hash of the token is stored, never the raw token.
-- Rows are written WITH TTL, so Cassandra expires sessions natively.
CREATE TABLE IF NOT EXISTS sessions_by_id (
    session_id  uuid PRIMARY KEY,
    user_id     text,
    token_hash  text,
    device      text,
    ip_address  text,
    region      text,
    data        text,
    created_at  timestamp,
    expires_at  timestamp
);

-- Secondary lookup: "show my active sessions / log out everywhere".
-- Cassandra has no joins, so we denormalize into a second table keyed
-- by user_id (query-first data modelling).
CREATE TABLE IF NOT EXISTS sessions_by_user (
    user_id     text,
    session_id  uuid,
    device      text,
    ip_address  text,
    created_at  timestamp,
    expires_at  timestamp,
    PRIMARY KEY (user_id, session_id)
);
