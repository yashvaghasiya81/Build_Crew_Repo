# Plan v2 (superseded, kept unchanged)

## Context
Same goal as v1: a demo of the secure RAG assistant from `RAG assistant architecture.docx`, built with the `flow.txt` workflow. What changed: the user supplied a final, compact folder tree. v2 adopts it as-is and adds back the v1 features it was missing (web widget, Ollama, `.claude/` guardrails, synthetic data, Drive connector). Optimizations: **files instead of sub-folders** wherever a module is small, cross-cutting concerns grouped in `core/`, synthetic data in `tests/fixtures/` instead of `data/` + `scripts/`, and ADRs as a section of ARCHITECTURE.md instead of `docs/adr/`. Result: 8 top-level folders instead of ~13, and src depth ≤ 2.

## Decisions (unchanged from v1)
Python 3.12 + FastAPI + `uv` · Google ADK with `LiteLlm` · per-task model routing (Ollama / Gemini / Claude / Groq) with primary + fallback · Postgres + pgvector + RLS · Redis semantic cache (per user) · bge-small-en-v1.5 + bge-reranker-base · Presidio guardrail (PII, financial, secrets, other users' records) · built-in JWT login behind `AuthProvider` (portal token later) · Local + Google Drive connectors (S3 later) · React + Vite widget · synthetic demo data.

## Folder architecture v2
Lines marked ＋ are additions to the user's tree.
```
rag-assistant/
├── CLAUDE.md                    # rules, repo map, exact test/lint/run commands (<200 lines)
├── README.md                  ＋ # human quickstart
├── pyproject.toml               # uv deps; ruff, mypy, pytest config
├── Dockerfile                   # one Python image, run as api or worker
├── docker-compose.yml           # postgres(pgvector), redis, ollama＋, api, worker, web＋
├── .env.example                 # API keys, DB/Redis URLs, Drive service-account path
├── .gitignore                 ＋ # .env, CLAUDE.local.md, .claude/settings.local.json
├── .mcp.json                  ＋ # Postgres MCP (read-only dev role)
├── .claude/                   ＋
│   ├── settings.json            # allowed cmds, deny .env reads, hook: ruff + pytest after edits
│   └── rules/                   # security.md (ACL/RLS invariants), testing.md
├── .github/workflows/ci.yml     # lint, mypy, unit, security tests, eval gate
│
├── configs/
│   ├── app.yaml                 # chunking, top-k, RRF weights, rerank, cache threshold/TTL,
│   │                            #   routing rules, enabled sources＋ (local, gdrive)
│   ├── models.yaml              # task → primary/fallback model (intent, sql, answer, judge)
│   └── guardrail.yaml           # entity types to mask/block per category
│
├── src/rag/
│   ├── api/                     # main.py, routes.py (/auth/login, /chat, /admin/ingest, /health),
│   │                            #   deps.py (current user + group ctx from JWT)
│   ├── agents/                  # Google ADK
│   │   ├── router.py            #   intent → vector | sql | both | unclear
│   │   ├── doc_qa.py            #   retrieve → answer with citations
│   │   ├── sql_qa.py            #   text-to-SQL → explain (phase 3)
│   │   ├── models.py            #   get_model(task) from models.yaml, fallback on error
│   │   └── prompts/             #   router.md, doc_qa.md, sql_qa.md (few-shot examples)
│   ├── retrieval/               # search.py (pgvector + full-text, RRF, rerank)
│   │                            #   store.py (pgvector writes/reads, ACL filter), embed.py＋
│   ├── ingestion/               # connectors.py (Base, Local, GDrive; S3 later), parse.py,
│   │                            #   chunk.py, tables.py＋ (CSV/Excel → SQL, phase 3),
│   │                            #   pipeline.py (incl. delete/ACL sync), worker.py (arq jobs)
│   ├── db/                      # models.py, session.py (SET LOCAL app.user_id),
│   │                            #   migrations/ (Alembic, incl. RLS + rag_reader role)
│   ├── core/                    # settings.py, auth.py (AuthProvider + LocalJWT), cache.py,
│   │                            #   guardrail.py, observability.py
│   └── sql/                     # validator.py (sqlglot SELECT-only), executor.py (phase 3)
│
├── web/                       ＋ # React + Vite widget: src/{App,Login,Chat}.tsx, embeddable build
├── evals/                       # golden_dataset.json, run_evals.py
├── tests/
│   ├── unit/
│   ├── security/                # ACL + RLS + cache-isolation + guardrail leak tests
│   └── fixtures/              ＋ # generate.py → HR policy PDF, leave_records/sales CSV, 4 users/2 groups
└── docs/
    ├── ARCHITECTURE.md          # Mermaid diagram, data flow, 5 access points, invariants,
    │                            #   "Decisions" section (replaces adr/)
    └── plans/                 ＋ # PLAN_v1.md, PLAN_v2.md
```

## Data model and request flow
Same as v1 (see below): users/groups, documents with ACL arrays, chunks with vector(384) + HNSW + tsvector for hybrid search, data tables with an owner column and RLS, `rag_reader` role, and the 6-step request flow enforcing all 5 access points.

## Defaults for points you skipped (change any before or during the build)
- **Tenancy**: single tenant in v1. deps.py carries user + groups. No `tenant_id` columns yet.
- **Worker queue**: arq on the existing Redis, with a cron job for periodic source sync.
- **Observability**: structlog JSON logs (request_id, user_id, route) + OpenTelemetry spans per layer + token/cost/latency per model call. Langfuse later.

## Build phases (TDD each: failing tests → implement → green, verified by exit codes)
**Phase 1 – Foundation**
- Scaffold the tree, `git init`, Dockerfile/compose, CLAUDE.md, `.claude/`, `.mcp.json`, CI.
- `core/settings.py` + `core/observability.py`.
- `db/` models + migrations, RLS policies, `rag_reader` role.
- `core/auth.py` + `/auth/login`.
- Tests: `tests/security`: 401 without or with a bad JWT; RLS blocks cross-user rows.

**Phase 2 – Document route, end to end**
- `ingestion/` (Local + GDrive connectors, parse, chunk, ACL capture, delete sync, arq worker).
- `retrieval/` (embed, store with ACL filter, hybrid + RRF + rerank).
- `agents/models.py` routing + fallback, `router.py` (vector / unclear in this phase), `doc_qa.py`.
- `core/cache.py` (user-scoped), `core/guardrail.py`, `/chat`, `web/` widget.
- `tests/fixtures/generate.py`, evals for route + recall@k/MRR + faithfulness.
- Tests: user A never gets B's chunks; the cache never crosses users; guardrail masks each category.

**Phase 3 – SQL route + "both"**
- `ingestion/tables.py` + table catalog, `sql/validator.py` + `executor.py`, `agents/sql_qa.py`.
- Router gains sql/both, plus result merging and wrong-route fallback. SQL answers are not cached.
- Tests: generated SQL can't see other users' rows; DELETE and multi-statement queries are rejected.
- Evals: ACL-leak count = 0 as a CI gate.

**Later**: S3/OneDrive connectors, OCR + vision, portal `ExternalJWTProvider`, tenant_id, Langfuse, sensitivity-based routing.

## Verification
- `uv run ruff check . && uv run mypy src && uv run pytest` passes, and `pytest tests/security` passes on its own.
- `docker compose up` → `uv run python tests/fixtures/generate.py` → ingest → log in as 2 users in the widget and ask:
  - "What is our leave policy?"
  - "How many leaves did I take this year?" (phase 3; per-user numbers)
  - "Did I exceed the leave limit?"
  - "Tell me about leave" (should get a follow-up question)
  - Ask about another user's data (should be refused or find nothing)
- `uv run python evals/run_evals.py` prints route accuracy, recall@k/MRR and faithfulness, with ACL leaks = 0. The CI eval gate is green.
- Swap the task mappings in `models.yaml` (Ollama ↔ Gemini ↔ Claude ↔ Groq) and confirm the flow still works. Stop the primary model and confirm the fallback takes over.

## Needed from you
API keys in `.env` (I never read it) · a Google Drive service-account JSON + a shared test folder (phase 2; the local connector is used until then) · whether this machine has a GPU (it decides the Ollama model size) · a GitHub repo, if CI should run there.
