"""Demo: region failure + failover, no Cassandra cluster needed.

Run:  python demo_failover.py

Simulates dc1 and dc2 as two in-memory regions with replication between
them (the same behaviour NetworkTopologyStrategy + LOCAL_QUORUM gives in
the real cluster), then kills dc1 and shows sessions surviving.
"""

from app.multi_region import MultiRegionSessionRepository
from app.repository import InMemorySessionRepository
from app.service import SessionService


def main():
    dc1 = InMemorySessionRepository(region="dc1")
    dc2 = InMemorySessionRepository(region="dc2")
    repo = MultiRegionSessionRepository(dc1, dc2)
    svc = SessionService(repo, region="dc1")

    print("=== 1. Create sessions (written to dc1, replicated to dc2) ===")
    alice, alice_token = svc.create_session(
        "alice", device="Pixel 8 / Chrome", ip_address="203.0.113.7",
        data={"cart": ["keyboard"]})
    bob, bob_token = svc.create_session(
        "bob", device="MacBook / Safari", ip_address="198.51.100.4")
    print(f"alice session {alice.session_id}  token={alice_token[:12]}... (hash stored)")
    print(f"bob   session {bob.session_id}  token={bob_token[:12]}... (hash stored)")
    print(f"replicas: dc1={dc1.get(alice.session_id) is not None} "
          f"dc2={dc2.get(alice.session_id) is not None}")

    print("\n=== 2. Normal read (served by dc1) ===")
    s = svc.get_session(alice.session_id, token=alice_token)
    print(f"alice data={s.data} served_by={repo.last_served_by}")

    print("\n=== 3. FAILURE: dc1 goes down ===")
    dc1.available = False
    print("dc1.available = False  (simulated region outage)")

    print("\n=== 4. Read during outage -> failover to dc2 ===")
    s = svc.get_session(alice.session_id, token=alice_token)
    print(f"alice still logged in: data={s.data} served_by={repo.last_served_by}")

    print("\n=== 5. New login during outage -> accepted by dc2 ===")
    carol, carol_token = svc.create_session(
        "carol", device="ThinkPad / Firefox", ip_address="192.0.2.9")
    print(f"carol session {carol.session_id} created while dc1 down")

    print("\n=== 6. dc1 recovers ===")
    dc1.available = True
    s = svc.get_session(bob.session_id, token=bob_token)
    print(f"bob session intact: device={s.device} served_by={repo.last_served_by}")
    print("In the real cluster, hinted handoff + read repair converge dc1 "
          "with writes accepted by dc2 during the outage.")

    print("\n=== 7. Logout (delete replicates to both regions) ===")
    svc.delete_session(alice.session_id)
    print(f"alice in dc1={dc1.get(alice.session_id) is not None} "
          f"dc2={dc2.get(alice.session_id) is not None}")
    print("\nDemo complete: no session was lost during the region failure.")


if __name__ == "__main__":
    main()
