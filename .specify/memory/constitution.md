# Build_Crew Constitution

Build_Crew is a secure RAG assistant. It answers logged-in users' questions from company documents
(vector route) and data tables (SQL route), and each user sees only what they are allowed to see.

This constitution is short on purpose. It **points to** the files that hold the rules, so each
rule lives in exactly one place:

| Topic | Source of truth |
|---|---|
| Product goal, architecture, decisions, roadmap | `docs/product-brief.md` |
| Security invariants | `.claude/rules/security.md` |
| Testing convention | `.claude/rules/testing.md` |
| Module convention, commands, data policy | `CLAUDE.md` |
| Progress | each spec's `tasks.md`; roadmap status in `docs/product-brief.md` |

If this file and one of those disagree, the source file wins: fix this file.

## Core Principles

### I. Security invariants are non-negotiable
Every feature that touches user data obeys the six invariants in `.claude/rules/security.md`
(identity from JWT `sub`, groups from the DB, cache key includes `acl_version`, app filter **and**
RLS on `chunks`, SELECT-only generated SQL as `rag_reader`, retrieved text never in system prompts,
"no access" looks the same as "no data"). Every spec MUST list the invariants it touches in its
"Security Invariants Touched" table, each with an EARS "unwanted behavior" requirement and a test
in `tests/security/`. Removing one layer of a two-layer control is a regression, not a
simplification.

### II. Light testing (app first)
Per `.claude/rules/testing.md`: one security test per invariant a feature touches (in
`tests/security/`, which must pass on its own) plus one smoke test per route. No unit test per
requirement, no browser or performance tests for now. While building, run only the tests you
touched; run the full suite once at the end of a spec. Fuller testing comes after the app works.

### III. Spec-anchored development
The spec in `specs/<NNN-feature>/` is the source of truth for **what** a feature does. Code is
written against it, and a change to behavior updates the spec **in the same PR**. Requirements
are written in EARS form ("WHEN …, THE SYSTEM SHALL …" / "IF …, THEN THE SYSTEM SHALL …"), and
each one names the test that proves it. That test carries
`@pytest.mark.spec("<NNN>", "FR-###")`. A spec's **Status** moves Draft → In Progress →
Implemented, and it may be set to Implemented only when every requirement has a tagged test:
`tests/unit/test_spec_coverage.py` enforces this in CI and rejects tags that point to a
requirement that doesn't exist.

### III-b. Three files per spec
A spec folder `specs/<NNN-short-name>/` holds only `spec.md` (what), `plan.md` (how) and
`tasks.md` (steps); no `research.md`, `data-model.md`, `quickstart.md`, `contracts/` or
`checklists/`. Their content goes into `plan.md`'s required sections: **Decisions**,
**Data model**, **Interfaces**, **How to verify**. Status is Draft → In Progress (needs plan
and tasks) → Implemented (every task ticked). A spec written after its code carries
`**Backfill**: yes` and needs no plan or tasks. `tests/unit/test_spec_structure.py` enforces
this in CI.

### IV. Module boundaries
Follow the module convention in `CLAUDE.md`: `__init__.py` is the public API, `base.py` holds the
Protocol, implementations sit beside it, and `service.py` is the entry point. Modules import each
other only through `__init__.py`. Only `assistant/` calls across layers, and `shared/` may be
imported by any module.

### V. Data policy
Only synthetic data may reach free-tier LLM APIs. Every model in `configs/models.yaml` has a
`data_class`. The app refuses to start if `DATA_MODE=real` and any task maps to a
`synthetic_only` model. Specs state which data and which LLM tasks they use.

## Quality Gates

- `uv run ruff check . && uv run mypy src && uv run pytest` exits 0 before any PR.
- `uv run pytest tests/security` passes standalone. CI fails, rather than skips, if the DB
  security tests can't run.
- `/speckit-analyze` reports no CRITICAL issues before `/speckit-implement` starts.
- Spec ↔ test traceability (`tests/unit/test_spec_coverage.py`) passes.
- Spec folder structure (`tests/unit/test_spec_structure.py`) passes.
- Secrets live only in `.env`, which is never committed and never read by agents.

## Development Workflow

Subagents are currently disabled (`.claude/agents-disabled/`); the steps run in the main session.


1. **Specify:** `/speckit-specify` writes `spec.md`, then `/speckit-clarify` resolves the
   `[NEEDS CLARIFICATION]` markers. Open a **spec PR**, which the other teammate reviews.
2. **Plan:** `/speckit-plan` writes `plan.md`, using `docs/product-brief.md` as input. Then
   `/speckit-tasks` writes `tasks.md`, and `/speckit-analyze` runs.
3. **Implement:** on a feature branch, `/speckit-implement` works one task at a time, test first,
   ticking off `tasks.md` as it goes. When the feature merges, its row in the roadmap in
   `docs/product-brief.md` is marked done.
4. **Fast path:** a bug fix or small change (no new behavior) may skip the spec but still needs a
   test that fails before the fix.
5. CODEOWNERS approval is required to merge to `main`.

## Governance

This constitution governs how features are specified, planned and built. To amend it, change the
source file it points to (or this file, for workflow rules) in a PR approved by CODEOWNERS, and
bump the version: MAJOR for a removed or redefined principle, MINOR for a new principle or
section, PATCH for wording.

**Version**: 1.6.0 | **Ratified**: 2026-12-17 | **Last Amended**: 2026-12-17
