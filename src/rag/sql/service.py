"""Entry point of sql/: `DataRoute.run(question, user, history) -> DataOutcome`.

A fixed order, no model in charge of it (spec 004 FR-001):

    catalog -> write (sql model) -> validate -> run (rag_reader, RLS) -> outcome

A rejected query never reaches the database and is reported as `kind="rejected"` with
its reason (FR-018). An empty result (no rows, or only NULLs) is `kind="empty"`. Every
other failure (model, database, timeout) is raised, so the assistant answers with the
generic error and runs no fallback (FR-022, FR-043).
"""

import uuid
from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from rag.access import User
from rag.shared import DataOutcome, DataOutcomeKind, TenantDatabases, Turn, user_session
from rag.sql.base import CatalogSource, QueryRejected, QueryRunner, QueryWriter
from rag.sql.catalog import PgCatalogSource
from rag.sql.config import SqlPolicy, load_sql_policy
from rag.sql.executor import PgQueryRunner
from rag.sql.validator import validate

# The raw text of a rejected query is kept for the audit record only, truncated.
MAX_AUDIT_SQL_CHARS = 4000


class DataRoute:
    def __init__(
        self,
        catalog: CatalogSource,
        writer: QueryWriter,
        runner: QueryRunner,
        policy: SqlPolicy,
    ) -> None:
        self._catalog = catalog
        self._writer = writer
        self._runner = runner
        self._policy = policy

    def run(self, question: str, user: User, history: Sequence[Turn]) -> DataOutcome:
        tables = self._catalog.tables(user)
        draft = self._writer.write(question, tables, history)
        try:
            query = validate(draft.sql_text, [t.name for t in tables], self._policy)
        except QueryRejected as rejected:
            return DataOutcome(
                kind="rejected",
                result=None,
                sql_text=draft.sql_text[:MAX_AUDIT_SQL_CHARS],
                reject_reason=rejected.reason,
                models=draft.models,
            )
        result = self._runner.run(query, user)
        descriptions = {t.name.lower(): t.description for t in tables}
        result = replace(result, sources=tuple(descriptions.get(t, t) for t in result.tables))
        kind: DataOutcomeKind = "empty" if result.is_empty else "rows"
        return DataOutcome(kind=kind, result=result, sql_text=query.sql, models=draft.models)


def build_data_route(
    engine: Engine | TenantDatabases, writer: QueryWriter, rag_config: Path
) -> DataRoute:
    """The production data route on the `rag_app` engine. `writer` is the ADK SQL agent
    (`AdkQueryWriter`) once 003's model router exists, or a fake in tests."""
    policy = load_sql_policy(rag_config)

    def sessions(user_id: uuid.UUID) -> AbstractContextManager[Session]:
        return user_session(engine, user_id)

    return DataRoute(PgCatalogSource(sessions), writer, PgQueryRunner(engine, policy), policy)
