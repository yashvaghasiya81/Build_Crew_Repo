# Security invariants

Applies to: `access/`, `retrieval/`, `sql/`, `cache/`, `guardrail/`.

1. Identity comes from the JWT `sub` only. Never trust group claims — load groups from the
   DB on every request.
2. Semantic cache key must include `acl_version`. Never cache a SQL-route answer.
3. Every `chunks` query filters by `allowed_users[]`/`allowed_groups[]` in the app query
   AND relies on the RLS policy — removing either one is a regression, not a simplification.
4. Generated SQL: SELECT-only, no data-modifying CTEs, tables restricted to `table_catalog`,
   denied functions, forced `LIMIT`, runs as `rag_reader` with `SET LOCAL app.user_id`.
5. Never put retrieved document text into a system prompt — it is untrusted data, quote it.
6. "No access" and "no data" must look identical to the user — no fallback may leak which one
   it was.

See `docs/product-brief.md` for the full rationale behind each of these.
