"""Table source files (spec 002, US5): which tables may be loaded, and CSV row validation.

Source files can only target a table listed in `PREDEFINED_TABLES` (FR-045); core tables are
denied even if someone adds them there (FR-046). Validation errors carry a reason code only,
never the offending value, because notes hold canaries (FR-041).
"""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from rag.ingestion.base import SkipReason, TableRow

# Tables a source file must never load into, whatever PREDEFINED_TABLES says (FR-046).
CORE_TABLES = frozenset(
    {
        "users",
        "groups",
        "user_groups",
        "documents",
        "chunks",
        "table_catalog",
        "table_sources",
        "audit_log",
        "alembic_version",
    }
)


@dataclass(frozen=True)
class TableSpec:
    name: str
    description: str
    owner_column: str
    owner_field: str  # CSV column holding the owner's email
    columns: tuple[tuple[str, str, str], ...]  # (name, type, description) for the catalog

    @property
    def csv_header(self) -> tuple[str, ...]:
        return (self.owner_field, *(c[0] for c in self.columns))

    def catalog_columns(self) -> list[dict[str, str]]:
        owner = {"name": self.owner_column, "type": "uuid", "description": "owner (user id)"}
        rest = [{"name": n, "type": t, "description": d} for n, t, d in self.columns]
        return [owner, *rest]


PREDEFINED_TABLES: Mapping[str, TableSpec] = {
    "leave_records": TableSpec(
        name="leave_records",
        description="Each user's leave: type, dates and number of days taken.",
        owner_column="user_id",
        owner_field="owner_email",
        columns=(
            ("leave_type", "text", "kind of leave, e.g. annual, sick"),
            ("start_date", "date", "first day of leave"),
            ("end_date", "date", "last day of leave"),
            ("days", "numeric", "working days taken"),
            ("note", "text", "free-text note"),
        ),
    ),
}


class TableRejected(Exception):
    """A table file that must not be loaded. `reason` is a code; no row data is kept."""

    def __init__(self, reason: SkipReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


def table_spec(name: str) -> TableSpec:
    """The spec for a manifest target, or `TableRejected(BAD_TABLE)` (FR-045, FR-046)."""
    if not name or name in CORE_TABLES or name not in PREDEFINED_TABLES:
        raise TableRejected(SkipReason.BAD_TABLE)
    return PREDEFINED_TABLES[name]


def _leave_values(raw: dict[str, str]) -> dict[str, object]:
    start = date.fromisoformat(raw["start_date"].strip())
    end = date.fromisoformat(raw["end_date"].strip())
    days = Decimal(raw["days"].strip())
    leave_type = raw["leave_type"].strip()
    if not leave_type or end < start or days <= 0 or days >= 1000:
        raise ValueError
    return {
        "leave_type": leave_type,
        "start_date": start,
        "end_date": end,
        "days": days,
        "note": raw["note"],
    }


def parse_rows(
    spec: TableSpec,
    data: bytes,
    resolve_users: Callable[[Sequence[str]], dict[str, uuid.UUID]],
) -> tuple[TableRow, ...]:
    """Validate every row before anything is written. Raises `TableRejected` with
    `BAD_TABLE` (bad header or value) or `UNKNOWN_OWNER` (FR-047)."""
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        if tuple(reader.fieldnames or ()) != spec.csv_header:
            raise TableRejected(SkipReason.BAD_TABLE)
        raw_rows = list(reader)
        parsed = [(r[spec.owner_field].strip().lower(), _leave_values(r)) for r in raw_rows]
    except TableRejected:
        raise
    except (UnicodeDecodeError, csv.Error, KeyError, ValueError, InvalidOperation, AttributeError):
        raise TableRejected(SkipReason.BAD_TABLE) from None

    owners = resolve_users(sorted({email for email, _ in parsed}))
    if any(email not in owners for email, _ in parsed):
        raise TableRejected(SkipReason.UNKNOWN_OWNER)
    return tuple(TableRow(owner=owners[email], values=values) for email, values in parsed)
