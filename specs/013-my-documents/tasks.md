# Tasks: "Which documents can I access?"

**Input**: `specs/013-my-documents/spec.md`, `specs/013-my-documents/plan.md`

**Tests**: LIGHT MODE. One security test file (invariant 3, both layers) and one smoke test of the route.

## Phase 1: Foundational

- [X] T001 Add `catalog` to `IntentLabel`, audit `Route`/`Intent`, `RouteTaken`, the `/chat` route literal and the evals route lists; add `VisibleDocument` to `shared/types.py`
- [X] T002 Migration `0006_catalog_intent.py`: allow `catalog` in `audit_log_intent_check`

## Phase 2: User Story 1 - See what I can ask about (P1)

- [X] T003 `PgChunkSearch.documents` (app ACL filter) and `Retriever.list_documents` (inside `user_session`) (FR-002)
- [X] T004 Intent instruction: the `catalog` label (FR-001)
- [X] T005 Assistant `_catalog` route: grouped list in code, output guardrail, not cached; `responses.NO_DOCUMENTS` (FR-001, FR-003, FR-004)
- [X] T006 [P] Security test `tests/security/test_catalog_acl.py` (FR-002)
- [X] T007 [P] Smoke test `tests/unit/assistant/test_catalog_route.py` (FR-001, FR-003, FR-004)

## Phase 3: Polish

- [X] T009 Guardrail: add `policy`/`policies` to the classifier's neutral terms + security test (FR-005)
- [X] T010 Readable document names instead of file names (FR-006)
- [X] T011 `overview` intent + migration 0007; area matching; per-document chunk query with ACL (FR-007, FR-008)
- [X] T012 Answer prompt asks for structured plain text; Telegram "Sources:" line with readable names (FR-009)
- [X] T013 Tests: overview smoke, area matching, chunk-by-id ACL, Telegram format
- [X] T014 Catalog shortcut for plain list questions + `access` neutral term (FR-010)
- [X] T015 Stop masking place names in answers (FR-011)
- [X] T016 Profile answer, own-notes route, "private" neutral term (FR-012)
- [X] T008 Add the question to `docs/MANUAL_TESTING.md`

## Dependencies

T001 → T002 → T003–T005 → T006–T008.
