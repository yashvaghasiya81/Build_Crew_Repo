"""Entry point of access/: log in, log out, and resolve the caller of each request."""

from rag.access.base import AuthError, AuthProvider, IssuedToken, User, UserGroupStore
from rag.access.passwords import DUMMY_HASH, verify_password


class AccessService:
    def __init__(self, auth: AuthProvider, store: UserGroupStore) -> None:
        self._auth = auth
        self._store = store

    def login(self, email: str, password: str) -> IssuedToken:
        record = self._store.get_user_by_email(email)
        # Hash even for unknown emails, so timing does not reveal which emails exist.
        ok = verify_password(password, record.password_hash if record else DUMMY_HASH)
        if record is None or not ok:
            raise AuthError("invalid credentials")
        return self._auth.issue(record.id)

    def logout(self, token: str) -> None:
        self._auth.verify(token)  # a revoked or invalid token cannot log out again
        self._auth.revoke(token)

    def current_user(self, token: str) -> User:
        """Identity from the token's `sub` only; groups loaded from the store every call."""
        verified = self._auth.verify(token)
        record = self._store.get_user(verified.user_id)
        if record is None:
            raise AuthError("invalid token")
        return User(
            id=record.id,
            email=record.email,
            groups=self._store.get_groups(record.id),
            acl_version=record.acl_version,
        )
