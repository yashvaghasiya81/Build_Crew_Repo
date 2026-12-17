"""Locally signed HS256 JWTs.

A token carries only `sub` (user id), `jti` (token id), `iat` and `exp`. It never carries
groups or roles: those are loaded from the database on every request.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import jwt

from rag.access.base import AuthError, IssuedToken, RevocationStore, VerifiedToken

ALGORITHM = "HS256"
_REQUIRED_CLAIMS = ["sub", "jti", "iat", "exp"]
MIN_SECRET_LENGTH = 32


def _utcnow() -> datetime:
    return datetime.now(UTC)


class LocalJWTProvider:
    def __init__(
        self,
        secret: str,
        *,
        ttl_minutes: int,
        revocations: RevocationStore,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        if len(secret) < MIN_SECRET_LENGTH:
            raise ValueError(f"JWT secret must be at least {MIN_SECRET_LENGTH} characters")
        self._secret = secret
        self._ttl = timedelta(minutes=ttl_minutes)
        self._revocations = revocations
        self._clock = clock

    def issue(self, user_id: uuid.UUID) -> IssuedToken:
        now = self._clock()
        claims = {
            "sub": str(user_id),
            "jti": uuid.uuid4().hex,
            "iat": now,
            "exp": now + self._ttl,
        }
        token = jwt.encode(claims, self._secret, algorithm=ALGORITHM)
        return IssuedToken(access_token=token, expires_in=int(self._ttl.total_seconds()))

    def _decode(self, token: str) -> VerifiedToken:
        try:
            # `algorithms` is pinned, so `alg: none` and algorithm-swap tokens are rejected.
            payload = jwt.decode(
                token,
                self._secret,
                algorithms=[ALGORITHM],
                options={"require": _REQUIRED_CLAIMS},
            )
            user_id = uuid.UUID(str(payload["sub"]))
            jti = payload["jti"]
            exp = int(payload["exp"])
        except (jwt.PyJWTError, ValueError, TypeError, KeyError) as exc:
            raise AuthError("invalid token") from exc
        if not isinstance(jti, str) or not jti:
            raise AuthError("invalid token")
        return VerifiedToken(user_id=user_id, jti=jti, expires_at=exp)

    def verify(self, token: str) -> VerifiedToken:
        verified = self._decode(token)
        if self._revocations.is_revoked(verified.jti):
            raise AuthError("invalid token")
        return verified

    def revoke(self, token: str) -> None:
        verified = self._decode(token)
        remaining = verified.expires_at - int(self._clock().timestamp())
        self._revocations.revoke(verified.jti, ttl_seconds=max(remaining, 1))
