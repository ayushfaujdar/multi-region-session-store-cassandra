# Multi-Region Fault-Tolerant User Session Store on Cassandra


**INT312 — Big Data Fundamentals (ETP Project)**  

**Ayush Kumar**  

**Registration No.: 12417634**  

**Section: K4EM002**  

**Lovely Professional University**  



## Abstract


User sessions are the state that keeps a person logged in between requests. If the session store is a single database in a single region, its failure logs out every user at once. This project builds a session store on Apache Cassandra that survives the loss of an entire region: sessions are replicated across two datacenters (dc1 and dc2) using NetworkTopologyStrategy with replication factor 2 per datacenter, written and read at LOCAL_QUORUM consistency, expired automatically using Cassandra's native TTL, and protected by storing only the SHA-256 hash of each session token. A Flask REST API exposes create, read, update, refresh, delete and list operations. The same service code runs against a real Cassandra cluster (provided as a Docker Compose setup with two simulated regions of two nodes each) and against an in-memory two-region store used for testing. All 19 automated tests pass, including failover tests in which the primary region is taken down and sessions continue to be served from the secondary region with no data loss.



## 1. Problem Statement


Modern web applications are stateless at the HTTP layer, so login state must live somewhere shared: the session store. Three requirements make this harder than it looks. First, availability: if the session store goes down, every user is effectively logged out, even if the application servers are healthy. Second, scale: session reads happen on nearly every request, so the store must handle very high read/write throughput with low latency. Third, expiry and security: sessions must disappear after a timeout, and a database leak must not hand attackers usable login tokens.

A single relational database in one region fails the first requirement and strains the second. This project addresses all three using Apache Cassandra, a distributed NoSQL database designed for multi-datacenter replication, tunable consistency and write-heavy workloads.



## 2. Why Cassandra


Cassandra is masterless: every node can accept writes, and data is replicated according to a configurable strategy. NetworkTopologyStrategy places a chosen number of replicas in each datacenter, which maps directly onto the multi-region requirement. Consistency is tunable per query, so the application can trade latency against freshness instead of accepting one global setting. Native per-row TTL removes expired sessions during compaction, with no application-side cleanup job. Finally, Cassandra's data model is query-first: tables are designed around the exact lookups the application performs, which suits session access patterns (by session ID, and by user ID) very well.



## 3. System Architecture


The system has three layers. The Flask API layer exposes REST endpoints and validates input. The service layer contains the business logic: token generation and hashing, TTL handling, sliding-expiration refresh, and metadata capture (device and IP address). The repository layer hides storage behind a single interface with two implementations: a Cassandra implementation using prepared statements at LOCAL_QUORUM, and an in-memory implementation that models two regions for testing and demonstration. A multi-region router replicates writes to both regions and fails reads over to the surviving region, mirroring what Cassandra's replication and driver failover do in the real cluster.

In the Docker deployment, dc1 consists of nodes cassandra-dc1-1 and cassandra-dc1-2, and dc2 of cassandra-dc2-1 and cassandra-dc2-2. GossipingPropertyFileSnitch tells Cassandra which datacenter and rack each node belongs to, which is the topology information NetworkTopologyStrategy needs. The API container connects with a datacenter-aware load-balancing policy preferring dc1 and failing over to dc2.



## 4. Data Model


The keyspace session_store uses NetworkTopologyStrategy with replication {'dc1': 2, 'dc2': 2}: every session exists on two nodes in each region, four copies in total. Losing one node, or one entire region, still leaves copies available.

Two tables serve the two access patterns, denormalized because Cassandra has no joins. sessions_by_id is keyed by session_id and holds user_id, token_hash, device, ip_address, region, a JSON data field for flexible session attributes, and creation/expiry timestamps. sessions_by_user is keyed by (user_id, session_id) and supports listing a user's active sessions and 'log out everywhere'. Rows are written USING TTL, so expiry is enforced by the database itself.



## 5. Consistency and Fault Tolerance


Writes and reads use LOCAL_QUORUM: a majority of replicas in the local datacenter must acknowledge. With RF=2 per datacenter this means both local copies in the normal case, surviving a single node failure, while avoiding cross-region latency on the hot path. Replication to the other datacenter happens asynchronously in the background, so cross-region consistency is eventual — an acceptable trade for sessions, where a brief delay in a new session appearing in the far region is harmless compared with paying inter-region latency on every request.

If the local datacenter becomes unreachable, the driver's datacenter-aware policy reroutes requests to the remote datacenter, where they are served at that datacenter's LOCAL_QUORUM. When the failed region returns, hinted handoff and read repair converge it with writes accepted during the outage. The net effect: a region failure is invisible to logged-in users.



## 6. Implementation


The service is written in Python with Flask. Creating a session generates a 256-bit URL-safe token with the secrets module; only its SHA-256 hash is stored, and the raw token is returned to the client exactly once. Verification hashes the presented token and compares digests in constant time. Each session records device (User-Agent) and IP metadata, an arbitrary JSON data payload, and an expiry timestamp; a refresh endpoint implements sliding expiration by re-writing the row with a fresh TTL.

All Cassandra queries are prepared statements with bound parameters, which are parsed once and prevent CQL injection. The repository interface means the identical service and API code runs unchanged against Cassandra or the in-memory two-region store, which is what makes the fault-tolerance behaviour unit-testable without a live cluster.



## 7. Testing and Results


The test suite contains 19 pytest tests in three groups, all passing. Session tests cover creation, retrieval, token hashing (asserting the raw token is never stored), wrong-token rejection, TTL expiry using an injected fake clock, sliding refresh, data update, deletion, per-user listing and token uniqueness. Failover tests verify that writes replicate to both regions, reads fail over to dc2 when dc1 is down, new logins are accepted by the surviving region during an outage, deletes replicate to both regions, and a total outage raises a clear error instead of silently losing data. API tests exercise the full lifecycle over HTTP, including 201/400/401/404 status codes.

A demo script reproduces the headline scenario end to end: sessions are created and replicated, dc1 is taken down, existing sessions continue to be served from dc2, a new login succeeds during the outage, dc1 recovers with sessions intact, and logout deletes from both regions. No session is lost at any point. A live API run in memory mode was also verified with curl (health, create, authenticated fetch, delete, and 404 after delete).



## 8. Limitations


The two regions are simulated. In Docker mode they are containers on one machine; in test mode they are in-memory stores. Real cross-region latency, network partitions, and clock skew are therefore modelled rather than physically reproduced, and performance numbers from this setup would not represent a production deployment. Cross-datacenter replication is asynchronous, so a session created in one region may take a short time to become visible in the other. Session data is stored as a JSON string for flexibility; very large payloads would belong in object storage. Authentication of the API itself (who may create sessions) is out of scope and would be handled by the calling application.



## 9. Conclusion


This project demonstrates how Cassandra's multi-datacenter replication, tunable consistency and native TTL solve the session-store problem: sessions survive node and region failures, expire automatically, and remain secure even if the database is leaked, because only token hashes are stored. The layered design — API, service, repository interface — keeps the storage engine replaceable and the fault-tolerance behaviour testable, which the 19 passing tests and the failover demo verify.



## References


[1] Apache Cassandra Documentation — Architecture, Replication and Consistency. https://cassandra.apache.org/doc/latest/

[2] DataStax, 'Cassandra Data Modeling' and NetworkTopologyStrategy documentation. https://docs.datastax.com/

[3] Lakshman, A. and Malik, P., 'Cassandra: A Decentralized Structured Storage System', ACM SIGOPS Operating Systems Review, 2010.

[4] Python cassandra-driver documentation. https://docs.datastax.com/en/developer/python-driver/

[5] Flask Documentation. https://flask.palletsprojects.com/

