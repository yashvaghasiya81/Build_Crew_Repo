"""Runs a valid query as `rag_reader` for one user (spec 004 FR-020 – FR-025, invariant 4).

One transaction per query, every setting transaction-local and the transaction always
rolled back, so nothing outlives the request (FR-024):

    SET TRANSACTION READ ONLY                       -- no write, whatever slipped through
    SELECT set_config('app.user_id', :uid, true)     -- as the connecting role (rag_app):
                                                    --   rag_reader may not call set_config
    SET LOCAL statement_timeout = <ms>              -- FR-022
    SET LOCAL search_path = <schema>, pg_temp       -- FR-023: temp objects can't shadow
    SET LOCAL ROLE rag_reader                       -- catalog tables only, RLS applies
    <the validated text>                            -- FR-020: never the model's raw output
    ROLLBACK

The user id comes from the `User` built from the token `sub` (FR-025); nothing in the
question or the generated query can set it, because the query is one SELECT and
`set_config` is denied to rag_reader at both layers.
"""

from typing import Any

import psycopg
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from rag.access import User
from rag.shared import QueryResult, TenantDatabases, ValidQuery, engine_for_user
from rag.sql.base import QueryFailed, QueryTimeout
from rag.sql.config import SqlPolicy

_QUERY_CANCELED = "57014"


class PgQueryRunner:
    role = "rag_reader"

    def __init__(self, engine: Engine | TenantDatabases, policy: SqlPolicy) -> None:
        self._engine = engine
        self._policy = policy

    def run(self, query: ValidQuery, user: User) -> QueryResult:
        policy = self._policy
        try:
            # Spec 020: the user's own tenant database.
            with engine_for_user(self._engine, user.id).connect() as conn:
                trans = conn.begin()
                try:
                    conn.execute(text("SET TRANSACTION READ ONLY"))
                    conn.execute(
                        text("SELECT set_config('app.user_id', :uid, true)"),
                        {"uid": str(user.id)},
                    )
                    # Both values are validated ints / a plain schema name (SqlPolicy).
                    conn.execute(
                        text(f"SET LOCAL statement_timeout = {policy.statement_timeout_ms:d}")
                    )
                    conn.execute(text(f"SET LOCAL search_path = {policy.search_path}, pg_temp"))
                    conn.execute(text(f"SET LOCAL ROLE {self.role}"))
                    columns, rows = self._fetch(conn.connection.dbapi_connection, query.sql)
                finally:
                    trans.rollback()
        except (psycopg.Error, DBAPIError) as exc:
            raise _translate(exc) from None
        return QueryResult(sql=query.sql, tables=query.tables, columns=columns, rows=rows)

    def _fetch(
        self, dbapi_conn: Any, sql: str
    ) -> tuple[tuple[str, ...], tuple[tuple[Any, ...], ...]]:
        # The raw cursor with no parameters: psycopg then does no placeholder parsing, so
        # `%` in a LIKE or `:` in a cast reach Postgres unchanged.
        with dbapi_conn.cursor() as cur:
            cur.execute(sql)
            columns = tuple(d.name for d in cur.description or ())
            rows = tuple(tuple(r) for r in cur.fetchmany(self._policy.max_rows))
        return columns, rows


def _translate(exc: Exception) -> Exception:
    orig = getattr(exc, "orig", exc)
    if getattr(orig, "sqlstate", None) == _QUERY_CANCELED:
        return QueryTimeout("query cancelled at the statement timeout")
    # The message may quote the query; keep it out of the error that callers may log.
    return QueryFailed("query failed")
