"""Session service: business logic on top of any SessionRepository."""

from __future__ import annotations

from .models import Session, utcnow
from .repository import SessionNotFound, SessionRepository

DEFAULT_TTL_SECONDS = 3600  # 1 hour


class InvalidToken(Exception):
    pass


class SessionService:
    def __init__(self, repository: SessionRepository,
                 default_ttl: int = DEFAULT_TTL_SECONDS, region: str = "dc1",
                 clock=utcnow):
        self.repo = repository
        self.default_ttl = default_ttl
        self.region = region
        self.clock = clock

    def create_session(self, user_id, device="unknown", ip_address="unknown",
                       data=None, ttl_seconds=None):
        """Create a session. Returns (session, raw_token_shown_once)."""
        if not user_id:
            raise ValueError("user_id is required")
        ttl = int(ttl_seconds or self.default_ttl)
        if ttl <= 0:
            raise ValueError("ttl_seconds must be positive")
        session, raw_token = Session.new(
            user_id=user_id, ttl_seconds=ttl, device=device,
            ip_address=ip_address, region=self.region, data=data,
            now=self.clock(),
        )
        self.repo.create(session, ttl)
        return session, raw_token

    def get_session(self, session_id, token=None):
        session = self.repo.get(session_id)
        if session is None:
            raise SessionNotFound(session_id)
        if token is not None and not session.verify_token(token):
            raise InvalidToken("token does not match session")
        return session

    def update_session_data(self, session_id, data):
        return self.repo.update_data(session_id, data)

    def refresh_session(self, session_id, ttl_seconds=None):
        return self.repo.touch(session_id, int(ttl_seconds or self.default_ttl))

    def delete_session(self, session_id):
        return self.repo.delete(session_id)

    def list_user_sessions(self, user_id):
        return self.repo.list_by_user(user_id)
