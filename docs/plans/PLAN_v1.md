# Plan v1 (previous version, kept unchanged)

## Context
`RAG assistant architecture.docx` describes a website chatbot that answers logged-in users' questions from company documents and data tables. Each user sees only data they are allowed to see. It has 2 pipelines: **ingestion** (docs → pgvector, tables → SQL) and **question → answer**. The question pipeline has 3 layers: (1) intent + access check + semantic cache, (2) retrieval/rerank or text-to-SQL, (3) output guardrail. `flow.txt` sets the engineering workflow: plan first, TDD, CLAUDE.md/ARCHITECTURE.md/ADRs, `.claude/` rules and hooks, and verification with evidence. `diagram.svg` gives the reference production RAG repo layout to follow (configs/, data/raw|processed, modular src/, evals/ with golden dataset, .mcp.json, .claude/ rules/skills/agents).
The folder currently has only these two files. It is not a git repo, so this is a greenfield build. Goal: a runnable demo that proves the full flow and its 5 access-control points, built so components can be swapped later.

## Decisions (from user)
| Area | Choice |
|---|---|
| Backend | Python 3.12 + FastAPI, managed by `uv` |
| Agent framework | **Google ADK**. Agents use `LiteLlm` so any provider plugs in |
| LLMs | **Per-task model routing** via `config/models.yaml`: intent → local Ollama (e.g. `qwen2.5:7b`), SQL + answer → paid/free API. Providers: Ollama, Gemini (free tier), Claude, Groq (free tier) |
| Runtime | Docker Compose: postgres+pgvector, redis, ollama, api, worker, web |
| Sources | Pluggable `SourceConnector` interface. Implement Local folder (tests) + **Google Drive** first; S3 stub/next |
| Auth (demo) | Built-in email+password → JWT, users/groups in Postgres, behind an `AuthProvider` interface. Later: `ExternalJWTProvider` verifies your portal's token (option C) with no other code changes |
| UI | React + Vite: login + chat, built as an embeddable widget |
| Embeddings / rerank | English: `BAAI/bge-small-en-v1.5` (384-d) + `BAAI/bge-reranker-base` (sentence-transformers, in-process) |
| Guardrail | Presidio + custom recognizers: PII, financial (cards, bank acct, salary), secrets (keys/tokens/passwords), other users' names/records |
| Cache | Redis (RedisVL semantic cache), keyed per user; SQL-route answers not cached |
| Test data | Synthetic: HR policy PDF, `leave_records`/`sales` CSV, 3–4 users across 2 groups |

## Repo layout: follows `diagram.svg` reference, with sibling folders for our extra parts
Folders marked ★ come from the reference. Everything else is an addition our architecture doc requires.
```
rag-assistant/
├── CLAUDE.md ★               # Core rules, architecture overview, exact test/lint commands (<200 lines)
├── CLAUDE.local.md ★         # Personal prefs (gitignored)
├── .mcp.json ★               # Shared MCP: Postgres (read-only dev role) for inspecting chunks/ACLs/RLS
├── .claude/ ★
│   ├── settings.json         # Allowed cmds (uv, pytest, ruff, docker compose), deny .env reads,
│   │                         #   PostToolUse hook: ruff + pytest -q on changed module
│   ├── settings.local.json   # Personal overrides (gitignored)
│   ├── rules/                # Path-scoped: chunking-rules.md, retrieval-eval.md, security.md
│   │                         #   (ACL/RLS invariants), testing.md, code-style.md
│   ├── skills/               # eval-retrieval/SKILL.md, ingest-source/SKILL.md, add-connector/SKILL.md
│   └── agents/               # retriever-debugger.md, access-control-auditor.md
├── configs/ ★
│   ├── rag_config.yaml ★     # Chunk size/overlap, embedding+reranker names, top-k, hybrid weights,
│   │                         #   cache similarity threshold + TTL
│   ├── models.yaml           # Per-task model routing (intent/sql/answer → ollama|gemini|claude|groq)
│   ├── sources.yaml          # Enabled connectors (local, gdrive, s3) + their settings
│   └── guardrail.yaml        # Entity types to mask/block per category
├── data/ ★
│   ├── raw/                  # Unprocessed source docs (+ synthetic demo data)
│   └── processed/            # Cleaned text + serialized chunks (JSONL), for debugging/reindex
├── src/rag/
│   ├── ingestion/ ★          # connectors/{base,local,gdrive,s3}.py, loaders/parsers (pdf, docx,
│   │                         #   csv/xlsx), table_loader, ACL capture, delete/permission sync
│   ├── chunking/ ★           # Recursive splitter (v1), semantic splitter later
│   ├── embeddings/ ★         # bge-small wrapper + batching
│   ├── vectorstore/ ★        # pgvector client, HNSW index, ACL metadata filter
│   ├── retrieval/ ★          # Hybrid search (pgvector + Postgres full-text, RRF), reranker,
│   │                         #   context assembly
│   ├── generation/ ★         # Prompt templates, LiteLlm client wrappers, citation formatting
│   ├── api/ ★                # FastAPI: /auth/login, /chat, /admin/ingest, /health  (+ CLAUDE.md)
│   ├── auth/                 # AuthProvider, LocalJWTProvider, ExternalJWTProvider (stub)
│   ├── agents/               # Google ADK: intent/sql/answer agents, tools, model router (models.yaml)
│   ├── sql/                  # Schema describer, sqlglot SELECT-only validator, RLS executor
│   ├── cache/                # User-scoped Redis semantic cache
│   ├── guardrail/            # Presidio + custom recognizers
│   └── db/                   # SQLAlchemy models, Alembic migrations, RLS policies  (+ CLAUDE.md)
├── evals/ ★
│   ├── golden_dataset.json ★ # Q&A + expected route + expected chunk IDs + asking user
│   └── run_evals.py ★        # Retrieval recall@k/MRR, faithfulness, route accuracy, ACL-leak check
├── tests/ ★                  # unit/ + integration/ (pipeline boundaries, access-control points)
├── web/                      # React + Vite embeddable chat widget
├── docs/                     # ARCHITECTURE.md (Mermaid), adr/001-004, api-reference, db-schema, deployment
├── scripts/gen_synthetic_data.py
├── docker-compose.yml  README.md  CHANGELOG.md
├── .env.example ★            # API keys, DB/Redis URLs, Drive service-account path
└── pyproject.toml ★          # uv deps, ruff, mypy, pytest config
```

## Data model (key points)
- `users(id, email, pw_hash)`, `groups`, `user_groups`.
- `documents(id, source, source_id, path, modified_at, allowed_users[], allowed_groups[], deleted)`.
- `chunks(id, document_id, text, embedding vector(384), metadata jsonb)` with an HNSW index. The ACL comes from the parent document.
- Data tables (`leave_records`, `sales`) each have an `owner_user_id`/`group_id` column. **RLS policy** `USING (owner_user_id = current_setting('app.user_id')::uuid OR …group…)`.
- `table_catalog(table_name, description, columns, embedding)` is used for table/route selection.
- Role `rag_reader`: SELECT only and RLS enforced. Every request runs in a transaction with `SET LOCAL app.user_id`.

## Request flow (ADK)
1. `POST /chat` → AuthProvider resolves the user **from the JWT only**. **(Access point 1)**
2. Intent agent (local model) returns `{route: vector|sql|both|unclear}` using the router prompt from the doc. `unclear` → asks a follow-up.
3. Semantic cache lookup, scoped to `user_id`, threshold in config. **(Point 2)**
4. Vector route: embed → pgvector search joined to documents with an ACL filter **(Point 3)** → rerank to top-k.
   SQL route: the SQL agent gets the table schemas and writes SELECT. A sqlglot validator allows a single SELECT only, and it runs as `rag_reader` with RLS **(Point 4)**.
   Wrong-route fallback: if a route finds nothing, try the other one.
5. Answer agent (paid/free API) writes the answer from chunks/rows with citations.
6. Guardrail masks or blocks **(Point 5)**. Store in cache unless the answer used SQL. Return.

## Build phases (TDD: write failing tests, then implement, each phase)
0. **Scaffold** (the full reference tree above): `git init`, `pyproject.toml`, docker-compose, CLAUDE.md + CLAUDE.local.md, `.mcp.json` (Postgres), `.claude/` settings/rules/skills/agents, `configs/*.yaml`, docs/ARCHITECTURE.md (Mermaid of the doc diagram) + ADRs, .gitignore (`.env`, `*.local.*`, `data/processed/`), ruff/mypy/pytest.
1. **DB + auth**: Alembic schema, RLS policies, read-only role, LocalJWTProvider, `/auth/login`. Tests: RLS blocks cross-user rows; a bad or missing JWT gets 401.
2. **Ingestion v1** (per doc scope: text PDFs + clean CSV/Excel): SourceConnector base, Local + Google Drive (service account; Drive permissions → allowed_users/groups by email), extract (pypdf/docx), chunk, embed, table loader + catalog description, deletion/permission sync. Synthetic data generator. Tests: ACL captured; deleted file removed.
3. **Model router**: `models.yaml` task→model, LiteLlm factory, provider fallback on error. Tests with mocked LiteLLM.
4. **Retrieval + SQL tools**: vector search with ACL filter, reranker, SQL agent + validator + safe executor. Tests: user A can't retrieve B's chunks/rows; `DELETE`/multi-statement rejected.
5. **ADK orchestration + cache**: intent agent, tools, both-route merging, wrong-route fallback, Redis semantic cache. Tests: cache never crosses users; SQL answers not cached.
6. **Guardrail**: Presidio + custom recognizers (PAN/Aadhaar/SSN, cards, IBAN/bank, API keys, salary, other users' names from the users table). Tests per category.
7. **Web widget**: login, chat, citations, loading/error states; served by compose.
8. **Evals** (`evals/`): `golden_dataset.json` with 50–100 synthetic questions (expected route, chunk IDs, asking user). `run_evals.py` reports route accuracy, recall@k/MRR, faithfulness (LLM judge), and an ACL-leak count that must be 0. Misroutes become few-shot examples.

Later (not v1): S3/OneDrive connectors, OCR + vision for scanned PDFs/charts, ExternalJWTProvider for the portal, sensitivity-based routing.

## Verification
- `uv run pytest` (unit + integration against dockerized Postgres/Redis) passes; `ruff`/`mypy` are clean. Check exit codes.
- `docker compose up` → seed synthetic data → log in as 2 different users in the widget and ask:
  "What is our leave policy?" (vector), "How many leaves did I take this year?" (sql, different per user), "Did I exceed the leave limit?" (both), "Tell me about leave" (follow-up). Ask about another user's leave → refused or no data.
- `uv run python evals/run_evals.py` prints route accuracy, recall@k/MRR and faithfulness, with ACL leaks = 0. Guardrail tests show masking.
- Switch `models.yaml` task mapping (Ollama ↔ Gemini ↔ Claude ↔ Groq) and confirm the same flow works.

## Still needed from you before/during build
- API keys (Gemini/Claude/Groq) in `.env`. I never read `.env`.
- For Google Drive: a service-account JSON + a test folder shared with it (Phase 2). Until then, the local connector is used.
- Machine specs: Ollama 7B needs ~8 GB RAM; with no GPU, a 3B model is used for intent.