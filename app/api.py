"""Flask HTTP API for the session store.

Endpoints:
    POST   /sessions                  create (returns raw token ONCE)
    GET    /sessions/<id>             fetch (header X-Session-Token optional)
    PATCH  /sessions/<id>             merge data into the session
    POST   /sessions/<id>/refresh     sliding-expiration refresh
    DELETE /sessions/<id>             logout / revoke
    GET    /users/<user_id>/sessions  list a user's active sessions
    GET    /health                    liveness + mode
"""

from __future__ import annotations

import os

from flask import Flask, Response, jsonify, request

from .dashboard import DASHBOARD_HTML
from .multi_region import MultiRegionSessionRepository
from .repository import InMemorySessionRepository, RegionUnavailable, SessionNotFound
from .service import InvalidToken, SessionService


def build_service() -> SessionService:
    """Cassandra if SESSION_STORE_MODE=cassandra, else in-memory dc1+dc2."""
    if os.getenv("SESSION_STORE_MODE", "memory") == "cassandra":
        from .cassandra_repository import CassandraSessionRepository
        repo = CassandraSessionRepository(
            local_dc=os.getenv("LOCAL_DC", "dc1"))
        return SessionService(repo, region=os.getenv("LOCAL_DC", "dc1"))
    dc1 = InMemorySessionRepository(region="dc1")
    dc2 = InMemorySessionRepository(region="dc2")
    return SessionService(MultiRegionSessionRepository(dc1, dc2), region="dc1")


def create_app(service: SessionService | None = None) -> Flask:
    app = Flask(__name__)
    svc = service or build_service()
    app.config["SESSION_SERVICE"] = svc

    def served_by():
        return getattr(svc.repo, "last_served_by", None) or svc.region

    @app.get("/")
    def dashboard():
        return Response(DASHBOARD_HTML, mimetype="text/html")

    @app.get("/health")
    def health():
        return jsonify(status="ok",
                       mode=os.getenv("SESSION_STORE_MODE", "memory"))

    @app.post("/sessions")
    def create_session():
        body = request.get_json(silent=True) or {}
        try:
            session, raw_token = svc.create_session(
                user_id=body.get("user_id"),
                device=body.get("device", request.headers.get("User-Agent", "unknown")),
                ip_address=body.get("ip_address", request.remote_addr or "unknown"),
                data=body.get("data"),
                ttl_seconds=body.get("ttl_seconds"),
            )
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        out = session.to_public_dict()
        out["served_by"] = served_by()
        out["token"] = raw_token  # shown once; only its hash is stored
        return jsonify(out), 201

    @app.get("/sessions/<session_id>")
    def get_session(session_id):
        try:
            session = svc.get_session(
                session_id, token=request.headers.get("X-Session-Token"))
        except SessionNotFound:
            return jsonify(error="session not found or expired"), 404
        except InvalidToken:
            return jsonify(error="invalid token"), 401
        out = session.to_public_dict()
        out["served_by"] = served_by()
        return jsonify(out)

    @app.get("/sessions")
    def list_all_sessions():
        repo = svc.repo
        if not hasattr(repo, "list_all"):
            return jsonify(error="listing not supported in this mode"), 501
        out = []
        for session in repo.list_all():
            d = session.to_public_dict()
            d["served_by"] = served_by()
            out.append(d)
        return jsonify(out)

    @app.patch("/sessions/<session_id>")
    def update_session(session_id):
        body = request.get_json(silent=True) or {}
        try:
            session = svc.update_session_data(session_id, body.get("data", {}))
        except SessionNotFound:
            return jsonify(error="session not found or expired"), 404
        return jsonify(session.to_public_dict())

    @app.post("/sessions/<session_id>/refresh")
    def refresh_session(session_id):
        body = request.get_json(silent=True) or {}
        try:
            session = svc.refresh_session(session_id, body.get("ttl_seconds"))
        except SessionNotFound:
            return jsonify(error="session not found or expired"), 404
        return jsonify(session.to_public_dict())

    @app.delete("/sessions/<session_id>")
    def delete_session(session_id):
        deleted = svc.delete_session(session_id)
        if not deleted:
            return jsonify(error="session not found or expired"), 404
        return jsonify(deleted=True, served_by=served_by())

    @app.get("/users/<user_id>/sessions")
    def list_user_sessions(user_id):
        sessions = svc.list_user_sessions(user_id)
        return jsonify([s.to_public_dict() for s in sessions])

    @app.get("/regions/status")
    def regions_status():
        repo = svc.repo
        if hasattr(repo, "status"):
            return jsonify(repo.status())
        return jsonify(regions={svc.region: {"available": True, "sessions": 0}},
                       total_sessions=0, failovers_served=0,
                       last_served_by=svc.region)

    @app.post("/regions/<name>/kill")
    def region_kill(name):
        return _region_ctl(name, False)

    @app.post("/regions/<name>/restore")
    def region_restore(name):
        return _region_ctl(name, True)

    def _region_ctl(name, available):
        repo = svc.repo
        if not hasattr(repo, "set_available") or \
                not repo.set_available(name, available):
            return jsonify(error=f"unknown region {name}"), 404
        return jsonify(region=name, available=available,
                       status=repo.status() if hasattr(repo, "status") else None)

    @app.errorhandler(RegionUnavailable)
    def region_down(exc):
        return jsonify(error=str(exc)), 503

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
