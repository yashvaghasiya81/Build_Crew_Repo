"""Database access: engine creation and per-user transactions.

Every query that touches user data must run inside `user_session`, which sets
`app.user_id` for that transaction only. Row-level security policies read it, so a
missing or wrong user id returns no rows rather than someone else's.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

_SCHEMES = ("postgresql://", "postgres://")


def normalize_url(url: str) -> str:
    """Point plain postgres URLs at the psycopg 3 driver this project installs."""
    for scheme in _SCHEMES:
        if url.startswith(scheme):
            return "postgresql+psycopg://" + url[len(scheme) :]
    return url


def make_engine(url: str) -> Engine:
    return create_engine(normalize_url(url), pool_pre_ping=True)


@contextmanager
def user_session(engine: Engine, user_id: uuid.UUID) -> Iterator[Session]:
    """One transaction scoped to `user_id`; commits on success, rolls back on error.

    `set_config(..., true)` is the parameterised form of `SET LOCAL`, so the id can
    never be used for SQL injection, and it is cleared when the transaction ends.
    """
    with Session(engine) as session, session.begin():
        session.execute(
            text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)}
        )
        yield session


__all__ = ["make_engine", "normalize_url", "user_session"]
