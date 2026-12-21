"""Entry point of access/: log in, log out, and resolve the caller of each request."""

import uuid

from rag.access.base import (
    AuthError,
    AuthProvider,
    BotLinkStore,
    IssuedToken,
    LinkCodeStore,
    TelegramGrant,
    User,
    UserGroupStore,
    UserRecord,
)
from rag.access.link_codes import (
    BOT_LINK_TTL_SECONDS,
    LINK_CODE_TTL_SECONDS,
    hash_code,
    hash_link_token,
    new_code,
    new_link_token,
)
from rag.access.passwords import DUMMY_HASH, verify_password
from rag.shared import CUBEGLE_SLUG


class AccessService:
    def __init__(
        self,
        auth: AuthProvider,
        store: UserGroupStore,
        link_codes: LinkCodeStore | None = None,
        link_key: bytes | None = None,
        bot_links: BotLinkStore | None = None,
        bot_link_ttl_seconds: int = BOT_LINK_TTL_SECONDS,
    ) -> None:
        self._auth = auth
        self._store = store
        self._link_codes = link_codes
        self._link_key = link_key
        self._bot_links = bot_links
        self._bot_link_ttl = bot_link_ttl_seconds

    def _active_user(self, user_id: uuid.UUID) -> UserRecord | None:
        """The user's row, or None if the user is gone or their tenant is not active (spec 015
        FR-004). Callers turn None into the same AuthError as any other failure."""
        record = self._store.get_user(user_id)
        if record is None or not record.tenant_active:
            return None
        return record

    def create_link_code(self, user_id: uuid.UUID) -> str:
        """A one-time code for the Telegram channel (spec 006 FR-002). Returned once; stored hashed."""
        if self._link_codes is None or self._link_key is None:
            raise AuthError("link codes are not configured")
        code = new_code()
        self._link_codes.put(hash_code(code, self._link_key), user_id, LINK_CODE_TTL_SECONDS)
        return code

    def redeem_link_code(self, code: str) -> TelegramGrant:
        """Trade a one-time code for a token of the user it was made for, plus a link token that
        renews it for the link's life (spec 006 FR-003, FR-005, FR-019).

        The code is deleted by the store in the same step it is read, so it works once. A deleted
        user gets nothing, so a stale code cannot revive an account.
        """
        if self._link_codes is None or self._link_key is None or self._bot_links is None:
            raise AuthError("link codes are not configured")
        user_id = self._link_codes.take(hash_code(code, self._link_key))
        if user_id is None or self._active_user(user_id) is None:
            raise AuthError("invalid link code")
        link_token = new_link_token()
        self._bot_links.put(
            hash_link_token(link_token, self._link_key), user_id, self._bot_link_ttl
        )
        issued = self._auth.issue(user_id)
        return TelegramGrant(
            access_token=issued.access_token,
            expires_in=issued.expires_in,
            link_token=link_token,
            link_expires_in=self._bot_link_ttl,
        )

    def refresh_bot_link(self, link_token: str) -> IssuedToken:
        """A new access token for the user a live link was made for (spec 006 FR-019, FR-020).
        An unknown, expired or revoked link, or a deleted user, gets AuthError. Never extends the link."""
        if self._link_key is None or self._bot_links is None:
            raise AuthError("bot links are not configured")
        key = hash_link_token(link_token, self._link_key)
        user_id = self._bot_links.get(key)
        if user_id is None:
            raise AuthError("invalid link token")
        if self._active_user(user_id) is None:
            self._bot_links.delete(key)
            raise AuthError("invalid link token")
        return self._auth.issue(user_id)

    def unlink_bot(self, link_token: str) -> None:
        """Revoke a link token (spec 006 FR-010). An unknown token is not an error."""
        if self._link_key is None or self._bot_links is None:
            raise AuthError("bot links are not configured")
        self._bot_links.delete(hash_link_token(link_token, self._link_key))

    def login(self, email: str, password: str, tenant: str | None = None) -> IssuedToken:
        """Password sign-in within one tenant (slug; default Cubegle, spec 015 FR-010)."""
        tenant_id = self._store.tenant_id_for_slug(tenant or CUBEGLE_SLUG)
        record = self._store.get_user_by_email(email, tenant_id) if tenant_id else None
        # Hash even for unknown emails or tenants, so timing does not reveal which exist.
        hashed = record.password_hash if record and record.password_hash else DUMMY_HASH
        ok = verify_password(password, hashed)
        if record is None or not ok or not record.password_hash or not record.tenant_active:
            raise AuthError("invalid credentials")
        return self._auth.issue(record.id)

    def logout(self, token: str) -> None:
        self._auth.verify(token)  # a revoked or invalid token cannot log out again
        self._auth.revoke(token)

    def current_user(self, token: str) -> User:
        """Identity from the token's `sub` only; groups loaded from the store every call."""
        verified = self._auth.verify(token)
        record = self._active_user(verified.user_id)
        if record is None:
            raise AuthError("invalid token")
        return User(
            id=record.id,
            email=record.email,
            groups=self._store.get_groups(record.id),
            acl_version=record.acl_version,
            tenant_id=record.tenant_id,
        )
