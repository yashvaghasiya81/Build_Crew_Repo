"""Login and per-request identity. Other modules import only from here."""

from rag.access.base import (
    AuthError,
    AuthProvider,
    BotLinkStore,
    IssuedToken,
    LinkCodeStore,
    OidcIdentity,
    RevocationStore,
    TelegramGrant,
    TenantInfo,
    User,
    UserGroupStore,
    UserRecord,
    VerifiedToken,
)
from rag.access.link_codes import BOT_LINK_TTL_SECONDS, LINK_CODE_TTL_SECONDS
from rag.access.local_jwt import LocalJWTProvider
from rag.access.memory_store import (
    InMemoryBotLinkStore,
    InMemoryLinkCodeStore,
    InMemoryRevocationStore,
    InMemoryUserGroupStore,
)
from rag.access.oidc import OidcVerifier
from rag.access.passwords import hash_password, verify_password
from rag.access.redis_link_codes import RedisBotLinkStore, RedisLinkCodeStore
from rag.access.redis_revocation import RedisRevocationStore
from rag.access.service import AccessService
from rag.access.sql_store import SqlUserGroupStore

__all__ = [
    "BOT_LINK_TTL_SECONDS",
    "LINK_CODE_TTL_SECONDS",
    "AccessService",
    "AuthError",
    "AuthProvider",
    "BotLinkStore",
    "InMemoryBotLinkStore",
    "InMemoryLinkCodeStore",
    "InMemoryRevocationStore",
    "InMemoryUserGroupStore",
    "IssuedToken",
    "LinkCodeStore",
    "LocalJWTProvider",
    "OidcIdentity",
    "OidcVerifier",
    "RedisBotLinkStore",
    "RedisLinkCodeStore",
    "RedisRevocationStore",
    "RevocationStore",
    "SqlUserGroupStore",
    "TelegramGrant",
    "TenantInfo",
    "User",
    "UserGroupStore",
    "UserRecord",
    "VerifiedToken",
    "hash_password",
    "verify_password",
]
