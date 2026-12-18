"""The SQL agent (spec 004 FR-002): the `sql` task through 003's model router.

A constant instruction, the catalog, question and turns as escaped data in the user
message, a JSON `{sql}` output and no tools: the model only writes text. Output that is
not that JSON becomes an empty draft, which validation rejects (no retry).
"""

from collections.abc import Sequence

from pydantic import BaseModel, ValidationError

from rag.shared import CatalogTable, ModelClient, Turn
from rag.sql.base import QueryDraft
from rag.sql.prompt import SQL_INSTRUCTION, build_sql_user_content

SQL_TASK = "sql"


class SqlDraft(BaseModel):
    sql: str = ""


class AdkQueryWriter:
    def __init__(self, client: ModelClient) -> None:
        self._client = client

    def write(
        self, question: str, catalog: Sequence[CatalogTable], history: Sequence[Turn]
    ) -> QueryDraft:
        content = build_sql_user_content(question, history, catalog)
        reply = self._client.complete(SQL_TASK, SQL_INSTRUCTION, content, SqlDraft)
        try:
            sql_text = SqlDraft.model_validate_json(reply.text).sql
        except ValidationError:
            sql_text = ""
        return QueryDraft(sql_text=sql_text, models=(reply.model,))
