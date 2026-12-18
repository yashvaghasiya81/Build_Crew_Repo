# Implementation Plan: [FEATURE]

**Branch**: `[###-feature-name]` | **Date**: [DATE] | **Spec**: [spec.md](./spec.md)

<!--
  BUILD_CREW 3-FILE RULE (overrides the /speckit-plan command's default outputs):
  A spec folder holds ONLY spec.md, plan.md and tasks.md. Do NOT create research.md,
  data-model.md, quickstart.md, contracts/ or checklists/. Write that content into the four
  required sections of THIS file instead:
    research.md   -> ## Decisions
    data-model.md -> ## Data model
    contracts/    -> ## Interfaces
    quickstart.md -> ## How to verify
  tests/unit/test_spec_structure.py fails CI if any other file appears in the spec folder or
  if one of the four sections is missing. Keep each section short; write "None" if it truly
  doesn't apply (e.g. no schema change).
-->

## Summary

[One paragraph: what the spec requires and the technical approach.]

## Technical Context

**Modules touched**: [e.g., `src/rag/ingestion/` (new), `src/rag/shared/embeddings.py` (new)]

**New dependencies**: [package + why, or None]

**Storage**: [tables touched; Postgres roles used: `rag_app` / `rag_reader` / `rag_owner` (migrations only)]

**LLM tasks used**: [task names from `configs/models.yaml`, or None]

## Constitution Check

*GATE: must pass before tasks. Re-check after the design sections below.*

| Principle (`.specify/memory/constitution.md`) | How this plan complies |
|---|---|
| I. Security invariants | [each invariant from the spec's table → where it is enforced: app layer AND DB layer] |
| II. Light testing | [one security test per invariant touched + one smoke test per route] |
| III. Spec-anchored | [every FR maps to a task below] |
| IV. Module boundaries | [public API in `__init__.py`, Protocol in `base.py`, entry in `service.py`] |
| V. Data policy | [data used; models and their `data_class`] |

## Decisions

<!-- Replaces research.md. One row per real choice; skip the obvious. -->

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| [e.g., PDF parsing] | [e.g., pypdf] | [reason] | [e.g., unstructured: heavy deps] |

## Data model

<!-- Replaces data-model.md. New or changed tables, columns, indexes, RLS policies, grants,
     and state changes (e.g., when acl_version is bumped). "None" if no schema change. -->

- **[Entity / table]**: [fields, relations, constraints]
- **Migration**: [`000N_<name>.py`: what it adds; RLS ENABLE + FORCE + policy for new tables]
- **State changes**: [e.g., document ACL change → rewrite chunk ACL arrays → bump acl_version]

## Interfaces

<!-- Replaces contracts/. What other modules and tests code against. -->

- **Protocol** (`src/rag/<module>/base.py`): [class + method signatures]
- **Service entry** (`src/rag/<module>/service.py`): [function signatures]
- **API routes**: [method, path, request, response, error cases; or None]
- **Files / formats**: [input/output formats, config keys; or None]

## How to verify

<!-- Replaces quickstart.md. Manual steps to see the feature working (tests are in tasks.md). -->

1. [e.g., `docker compose up postgres redis`]
2. [e.g., `uv run python scripts/gen_synthetic_data.py`]
3. [e.g., check in pgAdmin: chunks have allowed_users/allowed_groups set]

## Source layout

```text
src/rag/[module]/
├── __init__.py   # public API
├── base.py       # Protocol
├── [impl].py
└── service.py
tests/unit/[module]/  tests/integration/  tests/security/
```

## Complexity Tracking

> Fill ONLY if the Constitution Check has a violation that must be justified.

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
