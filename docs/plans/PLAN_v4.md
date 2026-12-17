# Plan v4: Secure RAG Assistant (security-hardened, hackathon MVP slice)

> Current plan. v3, v2 and v1 stay unchanged in `plans.txt`. Step 0 saves all four into the repo as `docs/plans/PLAN_v{1,2,3,4}.md`.

## Context
v3 had a good layered design but left security gaps: the vector ACL was enforced only in app code, filtered HNSW lost recall, the cache went stale after an ACL change, data could reach free-tier LLMs, there was no defense against prompt injection, and group claims could be stale. It also had design holes: the embedder had no home, some items were dropped between versions, and some flows were underspecified. Its scope was too large for a hackathon. v4 keeps v3's structure and tech choices (including **Google ADK** as the agent framework), fixes those issues, and defines a first demo slice that includes both the document route and the SQL route.

Repo: build at the **root of `Build_Crew`** (an existing git repo with `README.md` and `.github/CODEOWNERS`). There is no `rag-assistant/` subfolder.

## Decisions (changes from v1–v3 in bold)
Python 3.12 + FastAPI + `uv` · Google ADK + `LiteLlm`, with per-task model routing in `models.yaml` (primary + fallback) · Postgres + pgvector **≥0.8** + RLS · Redis semantic cache · bge-small-en-v1.5 + bge-reranker-base · Presidio guardrail · local JWT behind `AuthProvider` · React + Vite widget · synthetic data · structlog + OpenTelemetry · arq worker.
**MVP:** local connector only (Google Drive comes next). The intent agent uses an API model until Ollama is added. **Data policy:** only synthetic data may go to free-tier APIs (Gemini free tier, Groq). `models.yaml` marks every model with `data_class: synthetic_only | internal`, and the app refuses to start if `DATA_MODE=real` and any task maps to a `synthetic_only` model.

## Folder structure (v3 + fixes, marked ＋)
```
Build_Crew/
├── README.md  .gitignore＋  CLAUDE.md  CLAUDE.local.md  .mcp.json  .env.example
├── pyproject.toml  Dockerfile  docker-compose.yml  # postgres(pgvector 0.8), redis, api, worker, web
├── .github/{CODEOWNERS, workflows/ci.yml}
├── .claude/{settings.json, rules/security.md, rules/testing.md}   # skills/agents later
├── configs/
│   ├── rag_config.yaml     # chunking, top-k, RRF, rerank, cache threshold/TTL, latency budgets＋
│   ├── models.yaml         # task → primary/fallback + data_class＋
│   ├── sources.yaml＋       # enabled connectors (local now; gdrive, s3 later)
│   └── guardrail.yaml      # entity types to mask/block on input＋ and output
├── data/{raw,processed}/   # gitignored
├── scripts/gen_synthetic_data.py＋   # users/groups, HR policy PDF, leave_records/sales CSV, canaries
├── src/rag/
│   ├── ingestion/  access/  routing/  cache/  retrieval/  sql/
│   ├── generation/  guardrail/  assistant/  api/
│   └── shared/             # settings, db/ (session, migrations), llm.py, embeddings.py＋, audit.py＋, logging
├── web/  evals/{golden_dataset.json, run_evals.py}  tests/{unit,integration,security}/
└── docs/{ARCHITECTURE.md, plans/}
```
v3's module convention is unchanged: `__init__.py` is the public API, `base.py` holds the Protocol, implementations sit beside it, and `service.py` is the entry point. Only `assistant/` calls across layers. **Exception:** `shared/` may be imported by any module. That is where the embedder lives, so ingestion, retrieval and cache all use the same model.

## Security fixes (the 5 access points, hardened)
1. **Identity (access/)**: the user comes from the JWT `sub` only. Tokens expire in 15 minutes and carry a `jti` that can be revoked in Redis. **Groups are loaded from the DB on every request**, never from claims.
2. **Cache (cache/)**: the key is `(user_id, acl_version, question embedding)`. `acl_version` is a per-user counter that goes up on any ACL/group/document change or deletion during sync, so old entries are never reached. Answers that used the SQL route are not cached. Entries have a TTL.
3. **Vectors (retrieval/)**: `chunks` gets denormalized `allowed_users[]`/`allowed_groups[]` (GIN index) plus an **RLS policy**, in addition to the filter in the query. Use `SET hnsw.iterative_scan = relaxed_order` so filtered search still returns k results. Sync rewrites chunk ACLs when a document's ACL changes.
4. **SQL (sql/)**: sqlglot allows one SELECT only (no data-modifying CTEs), only tables from `table_catalog`, a deny-list of functions (`pg_sleep`, `pg_read_file`, `dblink`, `lo_*`, `set_config`), and a forced `LIMIT`. Queries run as `rag_reader` with `statement_timeout=5s`, a pinned `search_path`, and `SET LOCAL app.user_id`. **`rag_reader` also has `EXECUTE` revoked on the denied functions/extensions at the DB level**, so the sqlglot deny-list is a second layer, not the only control.
5. **Guardrail (guardrail/)**: **input**: a prompt-injection check on the question. Retrieved text is wrapped as quoted data and never placed in system prompts. **Output**: Presidio masks PII, financial data and secrets. "Other users' records" is checked by **row/chunk ownership** (the answer cites only sources the user may see), not by matching names.

**Audit (shared/audit.py)**: one record per request with user_id, route, retrieved chunk/document IDs, SQL text, model used, guardrail actions and latency.

## Flow details v3 left open
- **Intent**: returns `vector | sql | both | unclear` plus a confidence score. `unclear` returns a follow-up question. Conversation state is kept per `(user_id, session_id)` in Redis (last N turns, TTL).
- **Both**: the vector and SQL tools run in parallel. The answer agent gets two labeled context blocks (policy chunks and the user's rows) and cites each one.
- **Wrong-route fallback**: only on an *empty result with no error*. "No access" and "no data" look the same to the user (no leak through the fallback), and there is at most 1 fallback per request.
- **Latency budget**: p95 ≤ 6 s, set in `rag_config.yaml`. Each layer gets an OpenTelemetry span, and the evals report p95.
- **Rate limit**: per user in Redis (e.g. 20 requests/min), plus a daily token budget per user.

## Build phases (TDD: failing tests → implement → green)
0. **Scaffold**: the tree, `.gitignore`, `pyproject.toml`, compose, CLAUDE.md, `.claude/settings.json` + rules, CI (ruff, mypy, pytest), and `docs/plans/PLAN_v1-4.md`.
1. **Foundation**: `shared/` (settings, db, Alembic migrations for users/groups/documents/chunks/data tables/table_catalog, RLS on chunks and data tables, `rag_reader` role, audit, logging), `access/` + `/auth/login`.
   Security tests: 401 for a missing, bad, expired or revoked JWT. RLS blocks cross-user rows **and chunks** even when the app filter is skipped. A group removed in the DB takes effect on the next request.
2. **Ingestion + synthetic data**: `scripts/gen_synthetic_data.py` (4 users, 2 groups, a **canary token per user** in private docs and rows), `ingestion/` (local connector, parse, chunk, `shared/embeddings`, chunk ACL, table loader + catalog, delete/ACL sync that bumps `acl_version`).
   Tests: ACL captured on chunks. A deleted file is removed. An ACL change is propagated to chunks.
3. **Document route end to end**: `retrieval/` (hybrid + RRF + rerank, iterative scan), `routing/` (ADK intent agent), `generation/` (ADK answer agent + citations), `cache/`, `guardrail/` (input + output), `assistant/` (ADK orchestration), `api/` `/chat`, `web/` widget.
   Tests: a user with a restrictive ACL still gets k results. The cache never crosses users **or survives an ACL revoke**. Text injected into a document does not change behavior. Each guardrail category is masked. **`EXPLAIN ANALYZE` on the ACL-filtered vector query confirms it uses the HNSW index under RLS, not a sequential scan.**
4. **SQL route + both**: `sql/` (validator, executor), ADK SQL agent, both-route merging, wrong-route fallback.
   Tests: DELETE, multi-statement queries, data-modifying CTEs, denied functions and off-catalog tables are all rejected. Generated SQL never sees other users' rows. SQL answers are not cached.
5. **Evals + CI gate**: a golden dataset (50–100 questions with expected route, expected chunks and asking user). `run_evals.py` reports route accuracy, recall@k/MRR, faithfulness (LLM judge) and p95 latency, plus a **canary-leak count**: it scans answers, retrieved chunks and cache entries for other users' canaries and must find 0. The canary-leak count gates CI.

**After the demo**: Google Drive connector (service account, Drive permissions → ACL), Ollama for intent, S3/OneDrive, OCR + vision, portal `ExternalJWTProvider`, multi-tenant, Langfuse, `.claude/` skills and agents.

## Verification
- `uv run ruff check . && uv run mypy src && uv run pytest` exits 0. `uv run pytest tests/security` passes on its own.
- `docker compose up` → `uv run python scripts/gen_synthetic_data.py` → ingest → log in as 2 users in the widget and ask:
  - "What is our leave policy?" (vector)
  - "How many leaves did I take this year?" (sql, different for each user)
  - "Did I exceed the leave limit?" (both)
  - "Tell me about leave" (should get a follow-up question)
  - Ask about another user's leave (refused or no data)
  - Revoke a doc's ACL, re-sync, ask again (no stale cached answer)
- `uv run python evals/run_evals.py` shows canary leaks = 0, plus route accuracy, recall/MRR, faithfulness and p95 ≤ 6 s. The CI gate is green.
- Swap model mappings in `models.yaml` and confirm the flow still works. Stop the primary model and confirm the fallback takes over. Set `DATA_MODE=real` with a free-tier model mapped and confirm the app refuses to start.

## Needed from you
API keys in `.env` (I never read it) · confirm that the hackathon judges/demo use synthetic data only.
