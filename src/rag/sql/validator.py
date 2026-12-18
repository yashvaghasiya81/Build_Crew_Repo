"""The app-level check on generated SQL (spec 004 FR-010 – FR-017, security invariant 4).

`validate()` parses the model's text as Postgres and accepts only one plain read over
catalog tables:

- exactly one statement, whose root is a SELECT or a set operation of SELECTs (FR-010, FR-011);
- no data-modifying or other non-read node anywhere, so CTEs and subqueries are covered (FR-012);
- every table is a catalog table, unqualified or qualified with the data schema; system catalogs, other schemas,
  quoted look-alikes and functions in FROM are rejected (FR-013);
- no schema-qualified function call and no denied function, judged by the name Postgres
  will run, not by its spelling (FR-014);
- no SELECT ... INTO and no row locks (FR-015);
- the LIMIT is forced to at most `max_rows` (FR-016).

It returns the query re-rendered from the parsed tree; that text is the only one ever run
(FR-020). The database layer (rag_reader, RLS, read-only, timeout, revoked functions) is
the second, independent control, so nothing here is relied on alone.
"""

import logging
from collections.abc import Collection
from fnmatch import fnmatchcase

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import traverse_scope

from rag.shared import ValidQuery
from rag.sql.base import QueryRejected
from rag.sql.config import SqlPolicy

# sqlglot logs a warning that quotes the input when it falls back to a raw Command; the
# generated SQL must never reach a log line (FR-076).
logging.getLogger("sqlglot").setLevel(logging.CRITICAL)

DIALECT = "postgres"

# Any of these anywhere in the tree means the statement is not a plain read.
_NOT_READ: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Copy,
    exp.Command,
    exp.Set,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Grant,
    exp.Revoke,
)
_DATA_MODIFYING = (exp.Insert, exp.Update, exp.Delete, exp.Merge)
_ROOTS = (exp.Select, exp.SetOperation)


def validate(sql_text: str, catalog_tables: Collection[str], policy: SqlPolicy) -> ValidQuery:
    """Return the valid, LIMIT-forced query, or raise `QueryRejected(reason)`."""
    root = _parse_one(sql_text)
    if not isinstance(root, _ROOTS):
        raise QueryRejected("not_select")
    _check_nodes(root)
    tables = _check_tables(root, catalog_tables, policy.search_path)
    _check_functions(root, policy)
    _force_limit(root, policy.max_rows)
    return ValidQuery(sql=root.sql(dialect=DIALECT, comments=False), tables=tables)


def _parse_one(sql_text: str) -> exp.Expr:
    if not sql_text or not sql_text.strip():
        raise QueryRejected("not_single_statement")
    try:
        statements = sqlglot.parse(sql_text, read=DIALECT)
    except SqlglotError:
        raise QueryRejected("not_single_statement") from None
    parsed = [s for s in statements if s is not None]
    if len(statements) != 1 or len(parsed) != 1:
        raise QueryRejected("not_single_statement")
    return parsed[0]


def _check_nodes(root: exp.Expression) -> None:
    for node in root.walk():
        if isinstance(node, _DATA_MODIFYING):
            raise QueryRejected("data_modifying")
        if isinstance(node, _NOT_READ):
            raise QueryRejected("not_select")
        if isinstance(node, exp.Select):
            if node.args.get("into") is not None:
                raise QueryRejected("select_into")
            if node.args.get("locks"):
                raise QueryRejected("row_lock")


def _normalize(identifier: exp.Identifier) -> str:
    """Postgres folds unquoted names to lowercase and keeps quoted names exactly."""
    return identifier.name if identifier.quoted else identifier.name.lower()


def _real_table_ids(root: exp.Expression) -> set[int]:
    """Ids of the Table nodes that name database tables rather than CTEs, resolved by
    scope (so `WITH users AS (SELECT * FROM users)` still sees the inner, real `users`)."""
    try:
        scopes = traverse_scope(root)
    except SqlglotError:
        raise QueryRejected("off_catalog_table") from None
    return {
        id(source)
        for scope in scopes
        for source in scope.sources.values()
        if isinstance(source, exp.Table)
    }


def _check_tables(
    root: exp.Expression, catalog_tables: Collection[str], data_schema: str
) -> tuple[str, ...]:
    allowed = {t.lower() for t in catalog_tables}
    cte_names = {cte.alias_or_name.lower() for cte in root.find_all(exp.CTE)}
    real = _real_table_ids(root)
    used: list[str] = []
    for table in root.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise QueryRejected("table_function")
        name = _normalize(table.this)
        schema = table.args.get("db")
        if table.args.get("catalog") is not None:
            raise QueryRejected("off_catalog_table")
        # A CTE reference only when scope did not resolve it to a real table; anything
        # scope cannot account for is checked as a real table (fail closed).
        if schema is None and name in cte_names and id(table) not in real:
            continue
        if schema is not None and (
            not isinstance(schema, exp.Identifier) or _normalize(schema) != data_schema
        ):
            raise QueryRejected("off_catalog_table")
        if name not in allowed:
            raise QueryRejected("off_catalog_table")
        if name not in used:
            used.append(name)
    return tuple(used)


def _function_name(func: exp.Func) -> str:
    if isinstance(func, exp.Anonymous):
        return str(func.name).lower()
    # Typed nodes: the name Postgres will run is the one sqlglot renders.
    return func.sql(dialect=DIALECT).split("(", 1)[0].strip().lower()


def _check_functions(root: exp.Expression, policy: SqlPolicy) -> None:
    for func in root.find_all(exp.Func):
        if isinstance(func.parent, exp.Dot):
            raise QueryRejected("qualified_function")
        name = _function_name(func)
        if name in policy.denied_functions or any(
            fnmatchcase(name, pattern) for pattern in policy.denied_function_patterns
        ):
            raise QueryRejected("denied_function")


def _force_limit(root: exp.Expression, max_rows: int) -> None:
    limit = root.args.get("limit")
    current: int | None = None
    value: exp.Expression | None = None
    if isinstance(limit, exp.Limit):
        value = limit.expression
    elif isinstance(limit, exp.Fetch):
        value = limit.args.get("count")
    if isinstance(value, exp.Literal) and not value.is_string and str(value.this).isdigit():
        current = int(value.this)
    rows = max_rows if current is None or current > max_rows else current
    root.set("limit", exp.Limit(expression=exp.Literal.number(rows)))
