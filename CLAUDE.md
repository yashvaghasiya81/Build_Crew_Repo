# Build_Crew — Secure RAG Assistant

A chatbot that answers logged-in users' questions from company documents (vector route)
and data tables (SQL route), where each user sees only what they're allowed to see.

Full plan, decisions and build phases: `docs/plans/PLAN_v4.md` — that file is the source
of truth. Don't restate its content here; update it instead when decisions change.

## Architecture at a glance
- 2 pipelines: ingestion (docs → pgvector, tables → SQL) and question → answer.
- Question pipeline, 3 layers: (1) intent + access check + semantic cache, (2) retrieval/rerank
  or text-to-SQL, (3) output guardrail. Agents are orchestrated with Google ADK (`LiteLlm` models).

## Module convention (`src/rag/<module>/`)
- `__init__.py` — the public API: what other modules may import.
- `base.py` — the module's Protocol (interface), e.g. `VectorStore`, `AuthProvider`.
- implementation files beside it, e.g. `pgvector_store.py`, `local_jwt.py`.
- `service.py` — the module's one entry point, e.g. `retrieve(question, user)`.
- Modules import each other only through `__init__.py`. Only `assistant/` calls across layers.
  `shared/` is the one exception — any module may import it.

## Security invariants (see `.claude/rules/security.md` for detail)
1. User identity comes from the JWT `sub` only. Groups are loaded from the DB on every
   request, never from claims.
2. Cache key includes `acl_version`; SQL-route answers are never cached.
3. `chunks` carries `allowed_users[]`/`allowed_groups[]` plus RLS — filtering happens in the
   app query AND the database, never the app alone.
4. Generated SQL is SELECT-only, table-catalog-scoped, deny-listed functions, runs as
   `rag_reader` with RLS and `SET LOCAL app.user_id`.
5. Guardrail checks input (prompt injection) and output (PII/financial/secrets via Presidio);
   "other users' records" is enforced by chunk/row ownership, not name matching.

## Commands
- `uv run ruff check . && uv run mypy src && uv run pytest` — must exit 0 before any PR.
- `uv run pytest tests/security` — must pass standalone.
- `docker compose up` — postgres (pgvector), redis, api, worker, web.

## Data policy
Only synthetic data may reach free-tier LLM APIs. `configs/models.yaml` marks every model's
`data_class`; the app refuses to start if `DATA_MODE=real` and any task maps to a
`synthetic_only` model.
