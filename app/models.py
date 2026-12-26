"""Session data model and token helpers.

Security rule for this project: the raw session token is shown to the client
exactly once, at creation time. Only its SHA-256 hash is ever stored, so a
database leak does not leak usable tokens.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def generate_token() -> str:
    """Return a fresh, URL-safe, high-entropy session token."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """SHA-256 hex digest of a token. This is what gets stored."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass
class Session:
    session_id: str
    user_id: str
    token_hash: str
    device: str = "unknown"
    ip_address: str = "unknown"
    region: str = "dc1"  # region that accepted the write
    data: dict = field(default_factory=dict)
    created_at: datetime = field(default_factory=utcnow)
    expires_at: datetime = field(default_factory=utcnow)

    @classmethod
    def new(cls, user_id, ttl_seconds, device="unknown", ip_address="unknown",
            region="dc1", data=None, now=None):
        """Create a session plus its one-time raw token.

        Returns (session, raw_token). The caller must return raw_token to the
        client and then forget it; only session.token_hash is persisted.
        """
        now = now or utcnow()
        raw_token = generate_token()
        from datetime import timedelta

        session = cls(
            session_id=str(uuid.uuid4()),
            user_id=user_id,
            token_hash=hash_token(raw_token),
            device=device,
            ip_address=ip_address,
            region=region,
            data=dict(data or {}),
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
        return session, raw_token

    def is_expired(self, now=None) -> bool:
        return (now or utcnow()) >= self.expires_at

    def verify_token(self, token: str) -> bool:
        return secrets.compare_digest(self.token_hash, hash_token(token))

    def to_public_dict(self) -> dict:
        """API view of a session. Never includes the token or its hash."""
        d = asdict(self)
        d.pop("token_hash", None)
        d["created_at"] = self.created_at.isoformat()
        d["expires_at"] = self.expires_at.isoformat()
        return d
