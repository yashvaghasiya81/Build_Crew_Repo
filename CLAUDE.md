# Build_Crew — Secure RAG Assistant

A chatbot that answers logged-in users' questions from company documents (vector route)
and data tables (SQL route), where each user sees only what they're allowed to see.

Product goal, architecture decisions and roadmap: `docs/product-brief.md`. Feature detail lives
in `specs/<NNN-feature>/`. Don't restate either here; update them instead when decisions change.

## Architecture at a glance
- 2 pipelines: ingestion (docs → pgvector, tables → SQL) and question → answer.
- Question pipeline, 3 layers: (1) intent + access check + semantic cache, (2) retrieval/rerank
  or text-to-SQL, (3) output guardrail. Agents are orchestrated with Google ADK (`LiteLlm` models).

## How we build: spec-driven (GitHub Spec Kit)
- Principles: `.specify/memory/constitution.md`. Each feature lives in `specs/<NNN-feature>/`
  (`spec.md` → `plan.md` → `tasks.md`), and that spec is the source of truth for what the feature does.
- **3 files only** per spec folder: never create `research.md`, `data-model.md`, `quickstart.md`,
  `contracts/` or `checklists/`, even though `/speckit-plan` and `/speckit-specify` suggest them;
  put that content in `plan.md`'s Decisions / Data model / Interfaces / How to verify sections.
  `tests/unit/test_spec_structure.py` enforces it.
- Flow: `/speckit-specify` → `/speckit-plan` → `/speckit-tasks` → `/speckit-implement`
  (`/speckit-clarify` and `/speckit-analyze` are optional).
- Requirements are EARS ("WHEN …, THE SYSTEM SHALL …" / "IF …, THEN THE SYSTEM SHALL …").
  If a change alters behavior, update the spec in the same PR.
- **Testing: LIGHT MODE** (`.claude/rules/testing.md`): only one security test per invariant a
  feature touches plus one smoke test per route; skip unit tests per requirement, Playwright and
  performance tests, and skip tasks.md test tasks that aren't security tests. While building, run
  only the test file you touched; run the full suite once at the end of a spec. When a spec is
  Implemented, `tests/unit/test_spec_coverage.py` requires a tagged test only for requirements
  whose test path is in `tests/security/`.

Step-by-step commands for people: `docs/FEATURE_WORKFLOW.md`.

## Subagents: disabled
The subagents are switched off to save time and usage. Their files are in
`.claude/agents-disabled/`; move that folder back to `.claude/agents/` to turn them on again.
Do every step in the main session.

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
- `uv run ruff check . && uv run mypy src && uv run pytest` — must exit 0 before any PR (once per spec, not per task).
- `uv run pytest tests/security` — must pass standalone.
- `docker compose up` — postgres (pgvector), redis, api, worker, web (full-page chat site,
  `frontend/website`, :5173), widget (embeddable chatbot, `frontend/widget`, :5174).

## Data policy
Only synthetic data may reach free-tier LLM APIs. `configs/models.yaml` marks every model's
`data_class`; the app refuses to start if `DATA_MODE=real` and any task maps to a
`synthetic_only` model.
