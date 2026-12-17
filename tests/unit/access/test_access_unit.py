import uuid
from datetime import UTC, datetime, timedelta

import pytest

from rag.access import (
    AccessService,
    AuthError,
    InMemoryRevocationStore,
    InMemoryUserGroupStore,
    LocalJWTProvider,
    RedisRevocationStore,
    hash_password,
    verify_password,
)

SECRET = "k" * 32
ALICE = uuid.uuid4()
HR = uuid.uuid4()


def test_password_round_trip() -> None:
    stored = hash_password("pw-123")
    assert stored != "pw-123"
    assert verify_password("pw-123", stored)
    assert not verify_password("pw-124", stored)


def test_same_password_gets_different_salts() -> None:
    assert hash_password("same") != hash_password("same")


@pytest.mark.parametrize("stored", ["", "x", "scrypt$1$2$3$bad$bad", "bcrypt$abc"])
def test_malformed_stored_hash_never_verifies(stored: str) -> None:
    assert not verify_password("x", stored)


def test_short_secret_is_rejected() -> None:
    with pytest.raises(ValueError):
        LocalJWTProvider("short", ttl_minutes=15, revocations=InMemoryRevocationStore())


def test_issue_then_verify_returns_sub() -> None:
    p = LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore())
    token = p.issue(ALICE)
    assert p.verify(token.access_token).user_id == ALICE
    assert token.expires_in == 15 * 60


def test_token_expires_after_ttl() -> None:
    start = datetime.now(UTC) - timedelta(minutes=16)
    p = LocalJWTProvider(
        SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore(), clock=lambda: start
    )
    token = p.issue(ALICE).access_token
    with pytest.raises(AuthError):
        p.verify(token)


def test_each_token_gets_a_unique_jti() -> None:
    p = LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore())
    assert p.verify(p.issue(ALICE).access_token).jti != p.verify(p.issue(ALICE).access_token).jti


def test_revoke_rejects_token() -> None:
    p = LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore())
    token = p.issue(ALICE).access_token
    p.revoke(token)
    with pytest.raises(AuthError):
        p.verify(token)


def test_service_loads_groups_on_every_call() -> None:
    store = InMemoryUserGroupStore()
    store.add_user(ALICE, "a@example.com", hash_password("pw"))
    store.add_to_group(ALICE, HR)
    svc = AccessService(
        LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()), store
    )
    token = svc.login("A@Example.com ", "pw").access_token
    assert svc.current_user(token).groups == frozenset({HR})
    store.remove_from_group(ALICE, HR)
    assert svc.current_user(token).groups == frozenset()


def test_service_exposes_acl_version() -> None:
    store = InMemoryUserGroupStore()
    store.add_user(ALICE, "a@example.com", hash_password("pw"), acl_version=7)
    svc = AccessService(
        LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()), store
    )
    assert svc.current_user(svc.login("a@example.com", "pw").access_token).acl_version == 7


def test_login_with_bad_password_raises() -> None:
    store = InMemoryUserGroupStore()
    store.add_user(ALICE, "a@example.com", hash_password("pw"))
    svc = AccessService(
        LocalJWTProvider(SECRET, ttl_minutes=15, revocations=InMemoryRevocationStore()), store
    )
    with pytest.raises(AuthError):
        svc.login("a@example.com", "wrong")
    with pytest.raises(AuthError):
        svc.login("nobody@example.com", "pw")


class _FakeRedis:
    def __init__(self, fail: bool = False) -> None:
        self.keys: dict[str, int] = {}
        self.fail = fail

    def set(self, name: str, value: str, ex: int) -> None:
        self.keys[name] = ex

    def exists(self, name: str) -> int:
        if self.fail:
            import redis

            raise redis.ConnectionError("down")
        return int(name in self.keys)


def test_redis_revocation_sets_ttl() -> None:
    fake = _FakeRedis()
    store = RedisRevocationStore(fake)  # type: ignore[arg-type]
    store.revoke("abc", ttl_seconds=90)
    assert fake.keys == {"auth:revoked_jti:abc": 90}
    assert store.is_revoked("abc")
    assert not store.is_revoked("def")


def test_redis_down_fails_closed() -> None:
    store = RedisRevocationStore(_FakeRedis(fail=True))  # type: ignore[arg-type]
    assert store.is_revoked("anything")
