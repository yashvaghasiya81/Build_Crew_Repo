"""Entry point of access/: log in, log out, and resolve the caller of each request."""

import uuid

from rag.access.base import (
    AuthError,
    AuthProvider,
    IssuedToken,
    LinkCodeStore,
    User,
    UserGroupStore,
)
from rag.access.link_codes import LINK_CODE_TTL_SECONDS, hash_code, new_code
from rag.access.passwords import DUMMY_HASH, verify_password


class AccessService:
    def __init__(
        self,
        auth: AuthProvider,
        store: UserGroupStore,
        link_codes: LinkCodeStore | None = None,
        link_key: bytes | None = None,
    ) -> None:
        self._auth = auth
        self._store = store
        self._link_codes = link_codes
        self._link_key = link_key

    def create_link_code(self, user_id: uuid.UUID) -> str:
        """A one-time code for the Telegram channel (spec 006 FR-002). Returned once; stored hashed."""
        if self._link_codes is None or self._link_key is None:
            raise AuthError("link codes are not configured")
        code = new_code()
        self._link_codes.put(hash_code(code, self._link_key), user_id, LINK_CODE_TTL_SECONDS)
        return code

    def redeem_link_code(self, code: str) -> IssuedToken:
        """Trade a one-time code for a token of the user it was made for (spec 006 FR-003, FR-005).

        The code is deleted by the store in the same step it is read, so it works once. A deleted
        user gets nothing, so a stale code cannot revive an account.
        """
        if self._link_codes is None or self._link_key is None:
            raise AuthError("link codes are not configured")
        user_id = self._link_codes.take(hash_code(code, self._link_key))
        if user_id is None or self._store.get_user(user_id) is None:
            raise AuthError("invalid link code")
        return self._auth.issue(user_id)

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
