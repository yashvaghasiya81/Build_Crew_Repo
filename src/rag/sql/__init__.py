"""SQL route (spec 004): validate and run generated SQL as rag_reader.

Other modules (the assistant, the API) import only from here.
"""

from rag.sql.adk_sql import SQL_TASK, AdkQueryWriter, SqlDraft
from rag.sql.base import (
    CatalogSource,
    QueryDraft,
    QueryFailed,
    QueryRejected,
    QueryRunner,
    QueryTimeout,
    QueryWriter,
)
from rag.sql.catalog import PgCatalogSource
from rag.sql.config import SqlPolicy, load_sql_policy
from rag.sql.executor import PgQueryRunner
from rag.sql.prompt import SQL_INSTRUCTION, build_sql_user_content
from rag.sql.service import DataRoute, build_data_route
from rag.sql.validator import validate

__all__ = [
    "SQL_INSTRUCTION",
    "SQL_TASK",
    "AdkQueryWriter",
    "CatalogSource",
    "DataRoute",
    "PgCatalogSource",
    "PgQueryRunner",
    "QueryDraft",
    "QueryFailed",
    "QueryRejected",
    "QueryRunner",
    "QueryTimeout",
    "QueryWriter",
    "SqlDraft",
    "SqlPolicy",
    "build_data_route",
    "build_sql_user_content",
    "load_sql_policy",
    "validate",
]
