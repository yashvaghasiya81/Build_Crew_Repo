"""The semantic search is served by the HNSW index while RLS and the app filter are in
force (spec 003 FR-022; roadmap "EXPLAIN ANALYZE shows HNSW under RLS").

No planner settings are changed: on a realistic table (2,000 chunks a group may read,
statistics gathered), the database itself must choose the vector index.
"""

import json
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from rag.retrieval import PgChunkSearch, RetrievalConfig
from tests.chat_fakes import BagOfWordsEmbedder, make_user
from tests.conftest import ChatCorpus, insert_document

AsRole = Callable[[str, uuid.UUID | None], AbstractContextManager[Session]]
INDEX = "chunks_embedding_hnsw"


def _nodes(plan: dict[str, Any]) -> list[dict[str, Any]]:
    out = [plan]
    for child in plan.get("Plans", []):
        out += _nodes(child)
    return out


@pytest.mark.spec("003", "FR-022")
def test_explain_analyze_shows_hnsw_under_rls(
    owner_engine: Engine, as_role: AsRole, chat_corpus: ChatCorpus
) -> None:
    u = chat_corpus.users
    embedder = BagOfWordsEmbedder()
    topics = ["leave", "travel", "expenses", "security", "payroll", "onboarding", "benefits"]
    texts = [
        f"{topics[i % 7]} handbook section {i} rules and guidance number {i * 7}"
        for i in range(2000)
    ]
    with owner_engine.begin() as conn:
        insert_document(conn, "Handbook", texts, [], [u.hr], embedder)
    with owner_engine.connect() as conn:
        conn.execute(text("ANALYZE chunks"))
        conn.commit()

    search = PgChunkSearch(RetrievalConfig())
    params = search.semantic_params(
        make_user(u.alice, [u.hr]), embedder.embed(["travel handbook rules"])[0], 32
    )
    with as_role("rag_app", u.alice) as s:
        search.prepare_semantic(s)
        raw = s.execute(text("EXPLAIN (ANALYZE, FORMAT JSON) " + search.semantic_sql), params)
        plan = raw.scalar_one()
    plan = plan if isinstance(plan, list) else json.loads(plan)
    root = plan[0]["Plan"]
    print(json.dumps(plan, indent=1)[:4000])  # visible with -s / -v for the demo

    index_nodes = [n for n in _nodes(root) if n.get("Index Name") == INDEX]
    assert index_nodes, f"semantic search did not use {INDEX}"
    assert index_nodes[0]["Actual Rows"] > 0
    # RLS was in force: the policy's predicate is part of the plan.
    assert "app_current_groups" in json.dumps(plan)
