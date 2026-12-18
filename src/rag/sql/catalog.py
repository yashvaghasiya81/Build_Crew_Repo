"""Reads `table_catalog` (spec 002) as `rag_app`: the SQL agent's table list and the
validator's allow-list. Read on every request, so a sync change applies at once."""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from rag.access import User
from rag.shared import CatalogTable

Sessions = Callable[[uuid.UUID], AbstractContextManager[Session]]

_SELECT = text("SELECT table_name, description, columns FROM table_catalog ORDER BY table_name")


def _column_label(column: Any) -> str:
    if isinstance(column, dict):
        label = str(column.get("name", ""))
        if column.get("type"):
            label += f" ({column['type']})"
        if column.get("description"):
            label += f": {column['description']}"
        return label
    return str(column)


class PgCatalogSource:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    def tables(self, user: User) -> list[CatalogTable]:
        with self._sessions(user.id) as session:
            rows = session.execute(_SELECT).all()
        return [
            CatalogTable(
                name=str(name),
                description=str(description),
                columns=tuple(_column_label(c) for c in (columns or ())),
            )
            for name, description, columns in rows
        ]
