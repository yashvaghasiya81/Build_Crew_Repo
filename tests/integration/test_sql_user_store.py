"""SqlUserGroupStore against the real migrated schema (skipped without a test DB)."""

import uuid

from sqlalchemy import Engine, text

from rag.access import SqlUserGroupStore
from tests.conftest import Seed


def test_reads_user_and_groups(owner_engine: Engine, seed: Seed) -> None:
    store = SqlUserGroupStore(owner_engine)
    user = store.get_user(seed.alice)
    assert user is not None
    assert user.email == "alice@example.com"
    assert store.get_groups(seed.alice) == frozenset({seed.hr_group})
    assert store.get_groups(seed.bob) == frozenset()


def test_lookup_by_email_ignores_case(owner_engine: Engine, seed: Seed) -> None:
    user = SqlUserGroupStore(owner_engine).get_user_by_email("  ALICE@example.com")
    assert user is not None and user.id == seed.alice


def test_unknown_user_is_none(owner_engine: Engine, seed: Seed) -> None:
    store = SqlUserGroupStore(owner_engine)
    assert store.get_user(uuid.uuid4()) is None
    assert store.get_user_by_email("nobody@example.com") is None


def test_group_removal_is_seen_immediately(owner_engine: Engine, seed: Seed) -> None:
    store = SqlUserGroupStore(owner_engine)
    with owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM user_groups WHERE user_id = :u AND group_id = :g"),
            {"u": seed.bob, "g": seed.hr_group},
        )
        conn.execute(
            text("INSERT INTO user_groups (user_id, group_id) VALUES (:u, :g)"),
            {"u": seed.bob, "g": seed.hr_group},
        )
    assert store.get_groups(seed.bob) == frozenset({seed.hr_group})
    with owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM user_groups WHERE user_id = :u AND group_id = :g"),
            {"u": seed.bob, "g": seed.hr_group},
        )
    assert store.get_groups(seed.bob) == frozenset()
