# Plan v3: Secure RAG Assistant (clean, scalable structure)

> Current plan. v2 and v1 are kept unchanged below. On approval, step 0 saves all three into the repo as `docs/plans/PLAN_v{1,2,3}.md`.

## Context
We are building the secure RAG assistant from `RAG assistant architecture.docx`, following the `flow.txt` workflow. Features and tech choices are unchanged from v1. The v2 folder tree was messy. v3 follows the style of the `diagram.svg` reference (`configs/`, `data/`, `src/`, `evals/`, `tests/`, `.claude/`, `.mcp.json`) and organizes `src/` as **one package per pipeline stage / layer** from the architecture diagram, each behind a small interface. That makes a component (LLM, vector store, cache, source) swappable, and a layer can later become its own service without moving code around.

## Folder structure
```
rag-assistant/
├── CLAUDE.md                     # Core rules, architecture overview & test commands (<200 lines)
├── CLAUDE.local.md               # Personal workflow preferences (gitignored)
├── .mcp.json                     # Shared MCP servers (Postgres, read-only dev role)
├── .claude/
│   ├── settings.json             # Team permissions, allowed commands & hooks (ruff + pytest after edits)
│   ├── settings.local.json       # Personal overrides (gitignored)
│   ├── rules/                    # security.md (ACL/RLS invariants), chunking.md, testing.md
│   ├── skills/                   # eval-retrieval/, add-connector/ workflows
│   └── agents/                   # retriever-debugger.md, access-auditor.md
├── configs/
│   ├── rag_config.yaml           # Chunking, embedding model, top-k, RRF, rerank, cache thresholds
│   ├── models.yaml               # Model routing: task → primary / fallback model
│   └── guardrail.yaml            # Sensitive entity types to mask or block
├── data/
│   ├── raw/                      # Source documents & synthetic demo data (gitignored)
│   └── processed/                # Cleaned text & serialized chunks (gitignored)
├── src/rag/
│   ├── ingestion/                # Pipeline 1: connectors, parsers, chunking, embedding, table loading, sync
│   ├── access/                   # Layer 1: login, JWT, user context, security check
│   ├── routing/                  # Layer 1: intent agent (vector | sql | both | unclear)
│   ├── cache/                    # Layer 1: user-scoped semantic cache
│   ├── retrieval/                # Layer 2: vector store with ACL filter, hybrid search, reranking
│   ├── sql/                      # Layer 2: text-to-SQL, SELECT-only validator, RLS executor
│   ├── generation/               # Layer 2: answer agent, prompt templates, citations
│   ├── guardrail/                # Layer 3: sensitive-information check
│   ├── assistant/                # Orchestration: wires Layers 1→2→3 with Google ADK
│   ├── api/                      # FastAPI endpoints exposing the assistant & ingestion
│   └── shared/                   # Settings, database & migrations, LLM model registry, logging
├── web/                          # React + Vite embeddable chat widget
├── evals/
│   ├── golden_dataset.json       # Questions with expected route, source chunks & asking user
│   └── run_evals.py              # Route accuracy, recall/MRR, faithfulness, ACL-leak count
├── tests/                        # unit/, integration/, security/ (mirrors src/rag/)
├── docs/                         # ARCHITECTURE.md (diagram, data flow, decisions), plans/
├── docker-compose.yml            # Postgres + pgvector, Redis, Ollama, api, worker, web
├── Dockerfile                    # One image, runs as api or worker
├── .github/workflows/ci.yml      # Lint, type check, tests, security tests, eval gate
├── .env.example                  # Template for API keys & database credentials
└── pyproject.toml                # Dependencies & lint/test configuration
```

## One convention inside every `src/rag/<module>/`
Every module looks the same, so it scales by adding files, not by reorganizing:
```
retrieval/
├── __init__.py        # public API only (what other modules may import)
├── base.py            # interface (Protocol), e.g. VectorStore, Reranker
├── pgvector_store.py  # implementation(s), e.g. later qdrant_store.py
├── reranker.py
├── service.py         # the module's one entry point, e.g. retrieve(question, user)
└── CLAUDE.md          # module rules (only if non-obvious)
```
Rules: modules import each other only through `__init__.py`. Only `assistant/` calls across layers. Implementations are picked in `configs/`. Applied:
- `ingestion/`: `base.py` defines SourceConnector. Implementations are `local.py`, `gdrive.py` (`s3.py` later), plus `parsers.py`, `chunker.py`, `tables.py`, `worker.py`.
- `access/`: `base.py` defines AuthProvider. Implementations are `local_jwt.py` (`portal_jwt.py` later) and `deps.py`.
- `shared/llm.py`: `get_model(task)` reads `models.yaml` and does fallback. `shared/db/` holds session (SET LOCAL app.user_id) and migrations (incl. RLS).

## What stays the same as v1
Decisions table, data model, 6-step request flow with 5 access-control points, verification steps and "needed from you" (see v1 below). Defaults from v2 also stay: single tenant, arq worker on Redis, structlog + OpenTelemetry.

## Build phases (TDD: failing tests → implement → green)
1. **Foundation**: scaffold the tree, `shared/` (settings, db, migrations + RLS, logging), `access/`, CI. Security tests: 401 without a valid JWT; RLS blocks cross-user rows.
2. **Document route end to end**: `ingestion/` (local + Drive), `retrieval/`, `routing/` (vector/unclear), `generation/`, `cache/`, `guardrail/`, `assistant/`, `api/`, `web/`, synthetic data, evals.
3. **SQL route + both**: `ingestion/tables.py`, `sql/`, sql/both routing, wrong-route fallback. The ACL-leak = 0 eval becomes a CI gate.
4. **Later**: S3/OneDrive, OCR + vision, portal login, multi-tenant, Langfuse.

