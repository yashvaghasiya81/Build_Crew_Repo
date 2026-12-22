# Implementation Plan: Model gateway

**Branch**: `model-gateway` | **Date**: 2026-12-22 | **Spec**: [spec.md](./spec.md)

## Summary

`ModelRouter` (every model call already went through it) becomes the gateway: an ordered list of models per task, a
`LimitBook` that knows each free limit, waiting when all are full, and one trace span per decision.

## Constitution Check

| Principle | Status |
|---|---|
| Spec-driven, EARS, 3 files | Pass |
| Synthetic data only on free models | Pass: the startup check covers every listed model (FR-009) |
| Light testing | Pass: two security tests, plus the live check script |

## Decisions

| Decision | Chosen | Why | Rejected |
|---|---|---|---|
| Where | Inside the API (`rag.shared.llm`, `model_limits`) | No extra container (the PC is short of memory); one place already saw every call | LiteLLM proxy server; LiteLLM `Router` (no waiting by day/minute room per task as needed) |
| Counting | Minutes in memory, days also in Redis | The API is one process; the day count must survive a restart | All in Redis (a round trip per check) |
| SQL models | Only models checked on the leave questions | A wrong query gives a wrong number | Any model |
| NVIDIA thinking | Off (`enable_thinking: false`) | About 1 s instead of 7 to 15 s | On |
| Time | One budget per question, 100 s | nginx gives up at 120 s | A budget per call (three calls could add up to more) |
| Worker threads | 8 → 40 | With 8, the 9th call at the same moment used up its timeout in the queue | Async rewrite |
| Status page | Port 7880, this PC only | Tenant admins must not see the platform's limits | A tab in the admin panel |

## Data model

No database change. Redis keys `modelgw:<day>:<model or provider>` (a count, kept 2 days).

## Interfaces

- `configs/models.yaml`: per task `primary`, `fallback`, then any further names; options `share`, `heavy_from_chars`,
  `timeout`. `configs/model_gateway.yaml`: `limits`, `question_seconds`.
- `.env`: `NVIDIA_NIM_API_KEY` (optional).
- `POST /chat` → 503 `{"detail": "Many people are asking right now. Please try again in a minute."}` when all are full.
- `GET /ops/models` (only through `http://localhost:7880/models/status.json`): counts per model.
- Phoenix span `model_gateway <task>` with `gateway.model`, `gateway.waited`, `gateway.attempts`, `gateway.outcome`.

## How to verify

1. `uv run pytest tests/security/test_model_gateway_security.py tests/security/test_settings_security.py -q`
2. `docker compose up -d --no-deps api gateway`; open `http://localhost:7880/models/`.
3. `uv run python scripts/parallel_chat_check.py --users 6` (then 10, 20).
4. A new SQL model: put it first under `sql`, restart the API, ask the leave questions of `docs/MANUAL_TESTING.md` and
   compare the numbers; keep it only if all are right.
