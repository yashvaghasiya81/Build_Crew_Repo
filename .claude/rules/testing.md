# Testing convention

TDD: write a failing test before implementing, then make it pass.

- `tests/` mirrors `src/rag/` (`tests/unit/<module>/`, `tests/integration/`, `tests/security/`).
- `tests/security/` must pass standalone (`uv run pytest tests/security`) and covers the
  invariants in `.claude/rules/security.md` — ACL bypass, cross-user leakage, SQL injection,
  prompt injection.
- Every new module ships with at least one test proving its access-control behavior, not just
  its happy path.
