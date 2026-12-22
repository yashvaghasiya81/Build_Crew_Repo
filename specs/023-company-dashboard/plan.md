# Implementation Plan: Company dashboard

**Branch**: `023-company-dashboard` | **Date**: 2026-12-22 | **Spec**: [spec.md](./spec.md)

## Summary

The Admin tab "Usage" becomes "Dashboard": one new read-only route over the existing `audit_log`.

## Constitution Check

| Principle | Status |
|---|---|
| Spec-driven, EARS, 3 files | Pass |
| Access enforced in app and database | Pass: tenant filter, RLS as `rag_admin`, a database per company |
| Light testing | Pass: one security test |

## Decisions

| Decision | Chosen | Why | Rejected |
|---|---|---|---|
| Where | Our Admin panel | It already has a login per company | Phoenix or GoAccess: every signed-in user sees all companies |
| Data | `audit_log` as it is | Past days show at once | A new metrics table |
| Days | UTC | Same as the daily token limit | Local time per company |
| Thumbs up / down | Not now | Needs new storage and a chat change | — |

## Data model

Migration `0015_dashboard_columns.py`: `rag_admin` may also read `latency_ms`, `route`, `cache_hit` and `user_id` of
`audit_log` (own tenant only, by its row policy). SQL text, chunk and document ids stay unreadable for it.

## Interfaces

- `GET /admin/dashboard?days=30` (1 to 90) → totals, times in ms (null without answers) and `days[]`.
- `GET /admin/usage` stays as it was (spec 017 FR-010).

## How to verify

1. `uv run pytest tests/security/test_admin_security.py -q` with `TEST_ADMIN_DATABASE_URL` set.
2. Sign in as alice (Cubegle) and erin (Acme), open Admin → Dashboard, change the period.
