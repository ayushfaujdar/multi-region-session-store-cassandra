# Multi-Region Fault-Tolerant User Session Store on Cassandra

**INT312 — Big Data Fundamentals (ETP Project)**
Ayush Kumar · Registration No. 12417634 · Section K4EM002

A user-session store that keeps users logged in even when an entire
region (datacenter) fails. Sessions are replicated across two Cassandra
datacenters (`dc1`, `dc2`) with `NetworkTopologyStrategy`, written/read at
`LOCAL_QUORUM`, expired natively with Cassandra TTL, and protected by
storing only the SHA-256 hash of each session token.

---

## Architecture

```mermaid
flowchart LR
    Client["Client / Browser"] --> API["Flask Session API"]
    API -->|"LOCAL_QUORUM write/read"| DC1
    subgraph DC1["Region dc1"]
        N1["cassandra-dc1-1"]
        N2["cassandra-dc1-2"]
    end
    subgraph DC2["Region dc2"]
        N3["cassandra-dc2-1"]
        N4["cassandra-dc2-2"]
    end
    DC1 -.->|"async replication RF=2 per DC"| DC2
    API -.->|"failover if dc1 down"| DC2
```

```
                 ┌──────────────────────────────┐
   Client ─────► │  Flask Session API           │
                 │  (create/get/update/delete,  │
                 │   TTL, token hashing)        │
                 └──────┬───────────────┬───────┘
              LOCAL_QUORUM        failover
                        │               │
              ┌─────────▼────────┐  ┌───▼──────────────┐
              │ Region dc1       │  │ Region dc2       │
              │ dc1-1   dc1-2    │◄►│ dc2-1   dc2-2    │
              │  RF = 2          │  │  RF = 2          │
              └──────────────────┘  └──────────────────┘
                    async cross-DC replication
```

## Why Cassandra for sessions?

- **Write-heavy, key-based access** — every request does one lookup by
  `session_id`. Cassandra is built for exactly this: partition-key reads
  and writes at very high throughput, no joins needed.
- **No single point of failure** — masterless replication across regions;
  losing a node or a whole datacenter does not log anyone out.
- **Native TTL** — sessions expire by themselves (`USING TTL`); no cron
  job scanning for stale rows.
- **Tunable consistency** — sessions tolerate slight staleness, so we can
  use `LOCAL_QUORUM` for low latency instead of paying cross-region
  latency on every request.
- **Horizontal scale** — add nodes to add capacity; session volume grows
  linearly with users.

## Data model (query-first, denormalized)

```sql
CREATE KEYSPACE session_store
WITH replication = {'class':'NetworkTopologyStrategy','dc1':2,'dc2':2};

-- Hot path: lookup by session_id
CREATE TABLE sessions_by_id (
    session_id uuid PRIMARY KEY, user_id text, token_hash text,
    device text, ip_address text, region text, data text,  -- JSON
    created_at timestamp, expires_at timestamp
);

-- "My active sessions / log out everywhere": lookup by user_id
CREATE TABLE sessions_by_user (
    user_id text, session_id uuid, device text, ip_address text,
    created_at timestamp, expires_at timestamp,
    PRIMARY KEY (user_id, session_id)
);
```

Full DDL: [`schema.cql`](schema.cql). Only `token_hash` (SHA-256) is
stored — the raw token is returned to the client once at creation.

## Consistency & fault tolerance

| Concern | Choice | Why |
|---|---|---|
| Replication | `NetworkTopologyStrategy`, RF=2 per DC | 4 copies total, 2 per region; a full region loss still leaves 2 copies |
| Write consistency | `LOCAL_QUORUM` | Majority of the *local* DC acknowledges; no cross-region latency on the hot path |
| Read consistency | `LOCAL_QUORUM` | Read-your-writes within the region; survives one node failure per DC |
| Cross-DC replication | Asynchronous | dc2 converges in the background; brief staleness is acceptable for sessions |
| Region failure | Driver `DCAwareRoundRobinPolicy` failover | Requests reroute to dc2 at its `LOCAL_QUORUM`; hinted handoff + read repair converge dc1 after recovery |
| Expiry | Native TTL (`USING TTL`) | Expired sessions vanish during compaction; sliding refresh re-writes with fresh TTL |
| Queries | Prepared statements | Parsed once, bound parameters, no CQL injection |

## Project structure

```
app/
  models.py                Session model, token generation + hashing
  repository.py            Repository interface + in-memory (TTL) impl
  multi_region.py          dc1/dc2 routing, replication, failover reads
  cassandra_repository.py  Real Cassandra impl (prepared stmts, LOCAL_QUORUM)
  service.py               Business logic (create/get/update/refresh/delete)
  api.py                   Flask HTTP API
schema.cql                 Keyspace + tables (NetworkTopologyStrategy)
docker-compose.yml         2 simulated regions x 2 nodes + API
demo_failover.py           Region-failure demo (no cluster needed)
tests/                     19 pytest tests (sessions, failover, API)
docs/                      Project report (PDF + DOCX + markdown source)
```

The service layer depends only on the `SessionRepository` interface, so
the **same code** runs against real Cassandra or the in-memory dc1/dc2
pair used by tests and the demo.

## How to run

### Option A — local test/demo mode (no cluster needed)

```bash
pip install flask pytest
python -m pytest tests/ -v     # 19 tests
python demo_failover.py        # region failure + failover demo
python run.py                  # API on http://localhost:5000 (memory mode)
```

### Option B — real two-region Cassandra cluster (Docker)

```bash
docker compose up -d                       # 4 nodes: dc1 x2, dc2 x2 (+ API)
# wait ~1-2 min for gossip, then load the schema:
docker compose exec cassandra-dc1-1 cqlsh -f /schema.cql
docker compose exec cassandra-dc1-1 nodetool status   # see dc1/dc2 topology

# Simulate a region failure:
docker compose stop cassandra-dc1-1 cassandra-dc1-2
# API keeps serving sessions from dc2. Recover with:
docker compose start cassandra-dc1-1 cassandra-dc1-2
docker compose down -v                     # tear down
```

## API examples

```bash
# Create a session (token shown once; only its hash is stored)
curl -X POST localhost:5000/sessions -H 'Content-Type: application/json' -d '{
  "user_id": "alice", "device": "Pixel 8 / Chrome",
  "ip_address": "203.0.113.7", "data": {"cart": ["keyboard"]},
  "ttl_seconds": 3600 }'

# Fetch it (token verified against stored hash)
curl localhost:5000/sessions/<session_id> -H 'X-Session-Token: <token>'

# Update session data / refresh expiry (sliding expiration)
curl -X PATCH localhost:5000/sessions/<session_id> \
  -H 'Content-Type: application/json' -d '{"data": {"theme": "dark"}}'
curl -X POST localhost:5000/sessions/<session_id>/refresh \
  -H 'Content-Type: application/json' -d '{"ttl_seconds": 7200}'

# List a user's sessions, then log out
curl localhost:5000/users/alice/sessions
curl -X DELETE localhost:5000/sessions/<session_id>
```

## Verified output

### Test suite — 19 passed

```
$ python -m pytest tests/ -v
tests/test_api.py::test_health PASSED
tests/test_api.py::test_full_session_lifecycle PASSED
tests/test_api.py::test_create_without_user_id_is_400 PASSED
tests/test_api.py::test_unknown_session_is_404 PASSED
tests/test_failover.py::test_write_is_replicated_to_both_regions PASSED
tests/test_failover.py::test_read_fails_over_when_primary_region_dies PASSED
tests/test_failover.py::test_write_accepted_by_surviving_region PASSED
tests/test_failover.py::test_delete_replicates_to_both_regions PASSED
tests/test_failover.py::test_both_regions_down_raises PASSED
tests/test_sessions.py::test_create_and_get_session PASSED
tests/test_sessions.py::test_raw_token_is_never_stored PASSED
tests/test_sessions.py::test_wrong_token_rejected PASSED
tests/test_sessions.py::test_ttl_expiry PASSED
tests/test_sessions.py::test_refresh_extends_expiry PASSED
tests/test_sessions.py::test_update_session_data PASSED
tests/test_sessions.py::test_delete_session PASSED
tests/test_sessions.py::test_list_user_sessions PASSED
tests/test_sessions.py::test_create_requires_user_id PASSED
tests/test_sessions.py::test_each_session_gets_unique_token PASSED
============================== 19 passed in 0.20s ==============================
```

### Failover demo — `python demo_failover.py`

```
=== 1. Create sessions (written to dc1, replicated to dc2) ===
alice session 0ae8a1a1-...  token=... (hash stored)
bob   session 4e1903c1-...  token=... (hash stored)
replicas: dc1=True dc2=True

=== 2. Normal read (served by dc1) ===
alice data={'cart': ['keyboard']} served_by=dc1

=== 3. FAILURE: dc1 goes down ===
dc1.available = False  (simulated region outage)

=== 4. Read during outage -> failover to dc2 ===
alice still logged in: data={'cart': ['keyboard']} served_by=dc2

=== 5. New login during outage -> accepted by dc2 ===
carol session 668282dd-... created while dc1 down

=== 6. dc1 recovers ===
bob session intact: device=MacBook / Safari served_by=dc1

=== 7. Logout (delete replicates to both regions) ===
alice in dc1=False dc2=False

Demo complete: no session was lost during the region failure.
```

### Live API (memory mode)

```
$ curl localhost:5000/health
{"mode":"memory","status":"ok"}

$ curl -X POST localhost:5000/sessions -d '{"user_id":"alice", ...}'
{
    "session_id": "f91ea9a8-3e9c-4b36-897f-6a327d892843",
    "user_id": "alice",
    "device": "Pixel 8 / Chrome",
    "ip_address": "203.0.113.7",
    "region": "dc1",
    "data": {"cart": ["keyboard"]},
    "token": "LvOzDjv4WRpNfV3ltiui3eHNXMIdDCeMDnjfNYLYHxY",
    "created_at": "2026-12-26T07:33:01+00:00",
    "expires_at": "2026-12-26T08:33:01+00:00"
}

$ curl -X DELETE localhost:5000/sessions/f91ea9a8-...
{"deleted":true}
$ curl localhost:5000/sessions/f91ea9a8-...
{"error":"session not found or expired"}
```

## Limitations (honest)

- The two "regions" are simulated: in Docker mode they are containers on
  one machine, and in test/demo mode they are in-memory stores. Real
  cross-region latency, network partitions and clock skew are modelled,
  not physically reproduced.
- Cross-DC replication is asynchronous, so a session created in dc1 may
  take a moment to appear in dc2 (eventual consistency across regions).
- Session `data` is stored as a JSON string for flexibility; very large
  session payloads should live in object storage instead.

## Report

Full project report: [`docs/`](docs/) (PDF + DOCX).
