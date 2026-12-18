# Testing convention: LIGHT MODE (app first, fuller testing later)

Goal right now: finish the RAG app. Keep testing small and fast.

- **Write only these tests:**
  1. one security test per security invariant a feature touches (`tests/security/`): ACL bypass,
     cross-user leakage, SQL injection, prompt injection, "no access" = "no data";
  2. one end-to-end smoke test per route (e.g. a question gets a cited answer).
  No unit test per requirement, no browser/Playwright tests, no performance tests, no
  "every FR has a test" sweeps. Skip "test first" sub-steps for non-security code.
- **While building, run only the tests you just touched:** `uv run pytest <that test file> -q`.
  Never run the full suite after each task.
- **Run the full suite once**, at the end of a spec (before the PR):
  `uv run ruff check . && uv run mypy src && uv run pytest`, and `uv run pytest tests/security`.
- Don't run DB tests from two sessions at the same time (they share the `rag_test` database).
- `tests/` mirrors `src/rag/` (`tests/unit/<module>/`, `tests/integration/`, `tests/security/`).
- Tag security tests with `@pytest.mark.spec("<NNN>", "FR-###")`; only requirements whose test
  path is in `tests/security/` must have a tagged test when a spec is Implemented.
