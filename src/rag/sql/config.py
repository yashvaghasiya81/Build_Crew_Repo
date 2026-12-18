"""SQL-route policy, read from the `sql:` block of `configs/rag_config.yaml` (spec 004 FR-017)."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

# A search_path entry the executor may pin: a plain lowercase schema name. It is
# interpolated into `SET LOCAL search_path`, so nothing else is allowed.
_SCHEMA = re.compile(r"^[a-z_][a-z0-9_]*$")


@dataclass(frozen=True)
class SqlPolicy:
    max_rows: int = 100
    statement_timeout_ms: int = 5000
    search_path: str = "rag"
    denied_functions: frozenset[str] = frozenset()
    denied_function_patterns: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.max_rows < 1:
            raise ValueError("sql.max_rows must be >= 1")
        if self.statement_timeout_ms < 1:
            raise ValueError("sql.statement_timeout_seconds must be > 0")
        if not _SCHEMA.match(self.search_path):
            raise ValueError("sql.search_path must be one plain schema name")


def load_sql_policy(rag_config_path: Path) -> SqlPolicy:
    with rag_config_path.open(encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f) or {}
    s = config.get("sql") or {}
    return SqlPolicy(
        max_rows=int(s.get("max_rows", SqlPolicy.max_rows)),
        statement_timeout_ms=int(float(s.get("statement_timeout_seconds", 5)) * 1000),
        search_path=str(s.get("search_path", SqlPolicy.search_path)),
        denied_functions=frozenset(str(n).lower() for n in s.get("denied_functions") or ()),
        denied_function_patterns=tuple(
            str(p).lower() for p in s.get("denied_function_patterns") or ()
        ),
    )
