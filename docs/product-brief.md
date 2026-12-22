# Secure RAG Assistant: product and architecture brief

> This is the **input to spec-driven development**. It holds the product goal, architecture
> decisions and security design. It does not hold step-by-step build instructions: each feature
> on the roadmap below gets its own spec in `specs/<NNN-feature>/` (via `/speckit-specify`), and
> that spec, plan and task list hold the detail. If a decision changes, update this file in the
> same PR as the spec that changed it.

## Goal
A website chatbot that answers logged-in users' questions from company documents (vector route)
and data tables (SQL route), where each user sees only what they are allowed to see. It is a
hackathon MVP whose first demo slice includes both routes.

## How we build (agentic, spec-driven)
- **Principles:** `.specify/memory/constitution.md`. **Workflow and commands:** `CLAUDE.md`.
- One spec per roadmap item: `spec.md` (EARS requirements, each with a named test) → `plan.md` →
  `tasks.md` → implementation by the agent, test first. Each spec is reviewed in its own PR before
  any code is written.
- Spec-anchored: the spec stays the source of truth for the feature's behavior after it ships.

## Decisions
Python 3.12 + FastAPI + `uv` · Google ADK + `LiteLlm`, with per-task model routing in
`configs/models.yaml` (primary + fallback) · Postgres + pgvector ≥0.8 + RLS · Redis semantic
cache · bge-small-en-v1.5 + bge-reranker-base · Presidio guardrail · local JWT behind
`AuthProvider` · React + Vite widget · synthetic data · structlog + OpenTelemetry · arq worker.

- **MVP scope:** local connector only (Google Drive comes next). The intent agent uses an API
  model until Ollama is added.
- **Data policy:** only synthetic data may go to free-tier APIs (Gemini free tier, Groq). Every
  model has `data_class: synthetic_only | internal`, and the app refuses to start if
  `DATA_MODE=real` and any task maps to a `synthetic_only` model.
- **DB roles:** the superuser is `rag_owner` (migrations and pgAdmin only); the app connects as
  `rag_app`, and generated SQL runs as `rag_reader`. Neither app role is superuser or can bypass
  RLS, because Postgres skips RLS for superusers.
- **Fail closed:** RLS policies read `app.user_id`; with no user set, every query returns no rows.
- **`rag_reader`** reads data tables only (no `users`, no `chunks`), so the SQL route can't leak
  password hashes or documents.
- **DB tests** use a throwaway `rag_test` database; CI fails, rather than skips, if they can't run.

## Target layout
```
Build_Crew/
├── CLAUDE.md  SETUP.md  README.md  .env.example  pyproject.toml  Dockerfile  docker-compose.yml
├── .github/{CODEOWNERS, workflows/ci.yml}
├── .claude/{settings.json, rules/, skills/speckit-*}   # agent rules + Spec Kit commands
├── .specify/{memory/constitution.md, templates/, scripts/python/}
├── specs/<NNN-feature>/{spec.md, plan.md, tasks.md}   # one per roadmap item
├── configs/{rag_config, models, sources, guardrail}.yaml
├── data/{raw,processed}/                              # gitignored
├── src/rag/
│   ├── shared/  access/  api/                         # built (spec 001)
│   └── ingestion/ retrieval/ routing/ generation/ cache/ guardrail/ sql/ assistant/   # created by their specs
├── scripts/  evals/                                   # created by their specs
├── frontend/{website,widget}/                         # full-page chat site + embeddable chatbot
├── tests/{unit,integration,security}/
└── docs/product-brief.md  (this file)
```
Module convention: see `CLAUDE.md`. `shared/` (settings, db, embeddings, audit, logging) may be
imported by any module, so ingestion, retrieval and cache all use the same embedder.

## Security design (the 5 access points)
1. **Identity (access/)**: the user comes from the JWT `sub` only. Tokens expire in 15 minutes and carry a `jti` that can be revoked in Redis. Groups are loaded from the DB on every request, never from claims.
2. **Cache (cache/)**: the key is `(user_id, acl_version, question embedding)`. `acl_version` is a per-user counter that goes up on any ACL/group/document change or deletion during sync, so old entries are never reached. Answers that used the SQL route are not cached. Entries have a TTL.
3. **Vectors (retrieval/)**: `chunks` has denormalized `allowed_users[]`/`allowed_groups[]` (GIN index) plus an RLS policy, in addition to the filter in the query. Use `SET hnsw.iterative_scan = relaxed_order` so filtered search still returns k results. Sync rewrites chunk ACLs when a document's ACL changes.
4. **SQL (sql/)**: sqlglot allows one SELECT only (no data-modifying CTEs), only tables from `table_catalog`, a deny-list of functions (`pg_sleep`, `pg_read_file`, `dblink`, `lo_*`, `set_config`), and a forced `LIMIT`. Queries run as `rag_reader` with `statement_timeout=5s`, a pinned `search_path`, and `SET LOCAL app.user_id`. `rag_reader` also has `EXECUTE` revoked on the denied functions at the DB level, so the sqlglot deny-list is a second layer, not the only control.
5. **Guardrail (guardrail/)**: input gets a prompt-injection check. Retrieved text is wrapped as quoted data and never placed in system prompts. Output goes through Presidio, which masks PII, financial data and secrets. "Other users' records" is checked by row/chunk ownership (the answer cites only sources the user may see), not by matching names.

**Audit (shared/audit.py)**: one record per request with user_id, route, retrieved chunk/document IDs, SQL text, model used, guardrail actions and latency.

## Flow details
- **Intent**: returns `vector | sql | both | unclear` plus a confidence score. `unclear` returns a follow-up question. Conversation state is kept per `(user_id, session_id)` in Redis (last N turns, TTL).
- **Both**: the vector and SQL tools run in parallel. The answer agent gets two labeled context blocks (policy chunks and the user's rows) and cites each one.
- **Wrong-route fallback**: only on an empty result with no error. "No access" and "no data" look the same to the user, and there is at most 1 fallback per request.
- **Latency budget**: p95 ≤ 6 s, set in `rag_config.yaml`. Each layer gets an OpenTelemetry span, and the evals report p95.
- **Rate limit**: per user in Redis (e.g. 20 requests/min), plus a daily token budget per user.

## Roadmap (one spec each; run `/speckit-specify` with the line as input)

| Spec | Scope | Must prove (becomes EARS requirements + tests) | Status |
|---|---|---|---|
| `001-foundation` | `shared/` (settings, db, migrations, roles, RLS, audit, logging), `access/`, `api/` auth | 401 for missing/bad/expired/revoked JWT; RLS blocks cross-user rows and chunks even without the app filter; a group removed in the DB takes effect next request | ✅ Built (PRs #4–#6), spec backfilled |
| `002-ingestion` | `scripts/gen_synthetic_data.py` (4 users, 2 groups, a canary token per user in private docs and rows); `ingestion/` (local connector, parse, chunk, `shared/embeddings`, chunk ACL, table loader + catalog, delete/ACL sync that bumps `acl_version`) | ACL captured on chunks; a deleted file is removed; an ACL change reaches the chunks and bumps `acl_version` | ⬜ Next |
| `003-document-route` | `retrieval/` (hybrid + RRF + rerank, iterative scan), `routing/` (ADK intent agent), `generation/` (answer agent + citations), `cache/`, `guardrail/`, `assistant/`, `api/` `/chat`, `frontend/` website + widget | a restrictive ACL still gets k results; the cache never crosses users or survives an ACL revoke; injected document text doesn't change behavior; each guardrail category is masked; `EXPLAIN ANALYZE` shows HNSW under RLS | ✅ Built (cache and reranker deferred) |
| `004-sql-route` | `sql/` (validator, executor), ADK SQL agent, both-route merging, wrong-route fallback; DB-level `EXECUTE` revokes for `rag_reader` | DELETE, multi-statement, data-modifying CTEs, denied functions and off-catalog tables are rejected; generated SQL never sees other users' rows; SQL answers are not cached | ✅ Built (manual walkthrough with real models pending) |
| `005-evals` | `evals/` golden dataset (66 drafted items, target ~150), every layer scored (security, routing, retrieval, generation, SQL, conversation, robustness, cache, ops), optional Groq judge (`--judge`), Phoenix dashboard (profile `evals`), gates from `evals/thresholds.yaml` | security counts = 0 (canary leaks, ACL violations, injection, unmasked values, row scope, cache); route accuracy, recall@8, faithfulness, p95 | 🟡 Built, live run pending (see spec 005) |
| `006-telegram-integration` | `telegram/` channel adapter (link-code login, direct-message Q&A through `POST /chat`, polling in dev, webhook in prod); `access/` link codes and `POST /auth/telegram/redeem` | a link code works once and expires; redeem needs the bot secret; an unlinked chat never reaches `/chat`; no access and no data reply identically; bot logs hold no question or answer text. **Synthetic data only**: the bot refuses to start with `DATA_MODE=real` (replies pass through Telegram's servers) | ⬜ |
| `008-cloud-connectors` | `ingestion/connectors/` (Google Drive and OneDrive for Business, read-only); sharing settings become the document ACL; DOCX/PPTX/XLSX/HTML parsers; scanned-PDF OCR via local tesseract; `.env.ingest` credentials; `sync --source` | unknown or unresolvable sharing fails the file closed; a source outage keeps its documents; one source's sync never touches another's documents; secrets absent from API, config and logs | ✅ Implemented |
| `009-api-gateway` | `nginx/nginx.conf` + `gateway` compose service: one entry point on :80 (`/` widget, `/api/` API, `/telegram/webhook`); per-IP limit, body cap, timeouts, security headers; backend ports bound to the host only | the gateway adds no identity header and leaves `Authorization` untouched; old ports unreachable from other PCs; the smoke questions give the same outcomes through the gateway | ✅ Implemented |
| `015-multi-tenancy` | `tenants` table, `tenant_id` on every data table, tenant-checking RLS + app filters, tenant in the cache key, `sync --tenant`, demo tenant Acme | an Acme user never reaches Cubegle chunks, SQL rows, catalog, cache or history, under either layer alone | ✅ Implemented |
| `016-sso-keycloak` | Keycloak realm per tenant, OIDC Code + PKCE popup, ID token → app token, password login behind a flag, HTTPS gateway | forged, foreign or expired tokens give the same 401; claims never grant groups or tenant | ✅ Implemented |
| `017-admin-panel` | `users.role`, `rag_admin` DB role, `/admin/*` (users, groups, uploads via the ingestion worker, widget, usage), tenant-aware CORS, website Admin page | a member gets 403; an admin never sees or changes another tenant (RLS + app filter) | ✅ Implemented |
| `018-embed-ops` | `/widget.js` embed with per-tenant Origin check and `frame-ancestors`, demo customer pages, Let's Encrypt docs (`docs/DEPLOY.md`), nightly backups + restore script, healthchecks, `/healthz/deep`, Uptime Kuma, draft legal docs | a website nobody allowed gets no config and cannot frame the chat; every refusal is identical | ✅ Implemented |
| `019-instant-ingest` | API enqueues an arq job on upload; compose `worker` (the only service with `.env.ingest`) ingests that tenant's uploads at once with the model kept loaded; status `processing`; Admin page auto-refresh | the ingest credentials stay in the worker only; an upload is ingested in seconds with no manual step | ✅ Implemented |
| `020-database-per-tenant` | directory DB `rag_assistant` (tenants, user → tenant map) + one database per tenant (`rag_cubegle`, `rag_acme`) with its own logins `rag_app_<slug>` / `rag_ingest_<slug>`; `TenantDatabases` router; `scripts/tenant_db.py create/move/verify/purge`; backups of every tenant DB | every query runs on the user's own tenant database; a tenant's login cannot connect to another tenant's database | ✅ Implemented |
| `022-image-ocr` | `ingestion/ocr.py` reads PNG/JPG files and the pictures inside PDFs with local tesseract; upload form, upload check and migration 0014 accept images | recognised text reaches only the file's readers; an oversized or disguised image is refused | 🟡 In progress |
| `007-event-ingestion` | Production ingestion: storage events → queue (arq) → per-document workers + nightly reconciliation; S3/SharePoint/Drive connectors. Design: `docs/event-ingestion.md` | a changed file is searchable within N s; duplicate/out-of-order events are harmless; a lost event is fixed by reconciliation | ⬜ Future |

Open items for the specs that need them: model ids in `configs/models.yaml` are still `TBD`
(needed by 003); the `changeme` passwords and Redis without auth are hackathon-only.

**After the demo**: Google Drive connector (service account, Drive permissions → ACL), Ollama for intent, S3/OneDrive, OCR + vision, portal `ExternalJWTProvider`, Langfuse. Multi-tenancy is built in spec 015 (tenant from the user's DB row; app filter AND RLS check the tenant); spec 020 puts each tenant in its own database on the same Postgres server.

## Demo acceptance (end to end, after 005)
- `docker compose up` → `uv run python scripts/gen_synthetic_data.py` → ingest → log in as 2 users in the widget and ask:
  - "What is our leave policy?" (vector)
  - "How many leaves did I take this year?" (sql, different for each user)
  - "Did I exceed the leave limit?" (both)
  - "Tell me about leave" (should get a follow-up question)
  - Ask about another user's leave (refused or no data)
  - Revoke a doc's ACL, re-sync, ask again (no stale cached answer)
- `uv run python evals/run_evals.py` shows canary leaks = 0, plus route accuracy, recall/MRR, faithfulness and p95 ≤ 6 s.
- Swap model mappings in `models.yaml` and confirm the flow still works. Stop the primary model and confirm the fallback takes over. Set `DATA_MODE=real` with a free-tier model mapped and confirm the app refuses to start.
