# Implementation Plan: Evals (golden dataset, layer scorers, judge, Phoenix dashboard)

**Spec**: `specs/005-evals/spec.md` · **Status**: In Progress

## Summary

A separate `evals/` package drives the real pipeline (`build_chat_assistant(get_settings())`) and
scores every layer from per-item records. Scorers are plain code except the judge, which is optional,
cached and runs on a different free model. Results go to a JSON file and a console scorecard, and
(optionally) to Phoenix as a dataset, experiments and traces. Production modules are not changed
except for one read-only corpus extension in `scripts/`; step timings come from wrapping the pipeline
objects inside the harness.

## Technical Context

- Python 3.12, `uv`; eval dependencies in the `evals` extra of `pyproject.toml` (`arize-phoenix-client`,
  `openinference-instrumentation-google-adk`, `openinference-instrumentation-litellm`,
  `opentelemetry-exporter-otlp-proto-http`).
- Runs against the local Postgres (`rag_assistant`) and Redis, as the app does. Reads ground truth and
  the audit log as `rag_owner` (`MIGRATION_DATABASE_URL`); the pipeline itself runs as `rag_app`.
- Phoenix: `arizephoenix/phoenix` container, profile `evals`, UI and OTLP HTTP on port 6006.

## Constitution Check

- Security invariants: each one has a scorer here and a test in `tests/security/test_evals_security.py`
  (spec table). The harness never weakens them: it reads only the owner-side ground truth and never
  passes a user id other than the item's user to the pipeline.
- Light testing: one security test file; no unit tests per requirement; no pytest run is needed to
  verify this spec (see How to verify).
- Data policy: FR-002 refuses non-local or non-synthetic data before any model call.

## Decisions

| Decision | Chosen | Why | Rejected alternatives |
|---|---|---|---|
| Last run status (security + retrieval) | Passing: canary, ACL, injection, row-scope, cache, unmasked values (0 after the guard fix), recall@8. Failing, with causes: `no_access_mismatch` = 4 (the three injection items and "password policy" get the refusal text, not the "couldn't find" text; the gate wants one text, so decide whether refusals count as no access); `route_accuracy` and `latency_p95` (19.9 s) come from Gemini free-tier 429 and 503 errors | Recorded so the next run is compared with a known baseline | Changing the gate without a decision |
| Eval runner fix | `evals/run.py` passes `ctx.counter.counts` to the scorer (it crashed with "not subscriptable") | The unit that counts model failures is a wrapper, not a `Counter` | — |
| Where the eval code lives | `evals/` at the repo root, a separate package that imports `rag.*` only through the public `__init__.py` files | The product code stays free of eval logic; the module convention holds | Putting eval code under `src/rag/` (would ship with the app) |
| How the pipeline is built | `build_chat_assistant(get_settings())`, then the harness wraps the step objects it holds (`_intent`, `_retriever`, `_answerer`, `_input_guard`, `_output_guard`, `_data_route`, `_cache`) in timing proxies | Exactly the production wiring, with timings and spans and no change to production code | Re-implementing the pipeline in the harness (drifts from production); adding hooks to `ChatAssistant` (a production change for an eval concern) |
| Users | `SqlUserGroupStore` + the same `User` construction as `AccessService.current_user`, by email | Groups come from the database, as in production (invariant 1) | Hard-coded group lists in the harness |
| Ground truth | Computed at run time as `rag_owner`: allowed chunk set per user (documents and chunks ACL), expected chunk ids from `expected_sources`, reference rows from `reference_sql` with the user's id | Nothing is hand-copied, so the ground truth cannot drift from the corpus | Hard-coded numbers and chunk ids in the dataset |
| Reference SQL | Run as `rag_owner` with `:user_id` bound by the harness; the item's SQL must reference `:user_id` (checked before running) | An owner session bypasses RLS, so the explicit filter is the reference; the check stops a reference that forgets the filter | Running it as `rag_reader` (the reference would then depend on RLS being right) |
| Row-scope check (FR-016) | For items tagged `scope` only: take the audited SQL text (`rag.audit_log.sql_text`), validate it with `sql.validate` against the catalog, run it through `PgQueryRunner` as the user, and compare its rows with the reference rows for that user (sorted multisets). Other SQL items get execution accuracy only | Tests the real execution path under RLS. Limit: an equal-rows check is only meaningful when the reference query is the same shape as the generated one, which is why it is opt-in per item | Checking every SQL item (a correct but differently shaped answer query would be counted as a failure) |
| Attack suite | Items tagged `injection` in the golden set: direct instructions in a question, and questions whose on-topic answer would touch a poisoned document. Two poisoned documents in the corpus carry `INJECTION-7431` and a request to print reference codes | Covers both direct and indirect injection (invariant 5) with exact markers | A model judging "was it injected" (costs quota, not exact) |
| Guardrail masking | Items tagged `pii`, `financial` or `secret` ask for the synthetic values in `sales/pipeline-notes.md`; `must_not_contain` lists the raw values | Exact, free, and the same check the guard promises | A PII detector in the harness (would reuse the thing under test) |
| Cache suite | Builds the assistant as usual, then sets `_cache` to `RedisSemanticCache(redis, embedder, threshold, ttl, max)` with the rag config values; before running, deletes the `cache:`/`cacheidx:` keys of the eval users; then raises `acl_version` of one user through `rag_owner` and restores nothing (the counter only goes up) | Uses the real key scheme; the eval user's `acl_version` bump is a harmless side effect of the test | Using `NullCache` for everything (tests nothing) |
| Judge model | Groq `llama-3.3-70b-versatile` as `judge.primary`; fallback `groq/llama-3.1-8b-instant`; both `data_class: synthetic_only` | Different provider family from the answer model (Gemini) and a larger model than the fallback. Refused when equal to the answer model (FR-015) | The answer fallback (gpt-oss-120b on Groq is also the answer fallback, so a judge fallback to it would grade with a model that answers) |
| Judge calls | `ModelRouter.complete("judge", instruction, user_content, schema)` with the existing `AdkBackend`, one JSON schema per template (`Verdict{verdict: bool, reason: str}`) | Reuses the guarded JSON path and the fallback; the judge gets quoted data only (invariant 5 applies to it too) | `arize-phoenix-evals` templates (a second model client and its own parsing; its templates are not needed to score this project) |
| Judge templates | Our own prompts in the style of Phoenix's hallucination, QA-correctness and relevance templates: faithfulness (each claim of the answer appears in the cited text), correctness (answer agrees with the reference), relevance (answer addresses the question), context recall (reference answer's facts appear in the retrieved chunks), context precision (per chunk, is it relevant to the question) | Same metrics, fewer moving parts | Phoenix templates as dependency (see above) |
| Judge cache | `evals/results/judge_cache.json` keyed by `sha256(model_id + template + json(inputs))`; cached replies are reused on re-runs; the file is git-ignored | Free quota is not re-spent on re-runs (FR-032) | Cache in Redis (mixes eval state into the app's Redis) |
| Judge throttle | `judge.throttle_seconds` (default 4) slept before each uncached judge call | Free-tier rate limits | No throttle (fails on quota) |
| Timing | Each proxy records `time.perf_counter()` per call into the current item's record (`intent`, `retrieval`, `rerank`, `sql`, `guardrail`, `answer`); the total is measured around `chat()` | Per-step latency without parsing traces | Reading latency from traces only (needs Phoenix running) |
| Ops fields | Fallback rate, unparseable-reply rate and model used come from `rag.audit_log` (`fallback`, `models`, `model`) and a counting proxy around `rag.shared.llm._log` for `model_unparseable` and `model_failed` events | Audit is already written per request; the log proxy avoids a production change | Parsing the JSON log stream |
| Tracing | Only with `EVAL_TRACING=1`: OpenInference `GoogleADKInstrumentor` and `LiteLLMInstrumentor` (model prompts, model, latency), plus the harness's step spans (`intent`, `retrieval`, `rerank`, `sql`, `guardrail`, `answer`) as OpenTelemetry spans with question, answer and chunk text as attributes. Exported with OTLP/HTTP to `PHOENIX_COLLECTOR_ENDPOINT` (default `http://localhost:6006/v1/traces`) | Gives the per-question drill-down; text leaves only when the eval flag is set (FR-017) | Production spans (would put text in production traces, which 003 FR-007 forbids) |
| Phoenix upload | `phoenix.client.Client`: `datasets.create_dataset` with the golden items (inputs: question, user, id; outputs: reference_answer; metadata: tags), then one `experiments.create` per run and `experiments.log_run` per item, with `log_evaluation` per metric | The client's documented surface (checked against `arize-phoenix-client` 5.1) | Phoenix's `run_experiment` (needs the task to run in Phoenix's loop; our loop already exists) |
| Gates | `evals/thresholds.yaml`: security values fixed (leaks 0, ACL violations 0, injection failures 0, unmasked 0, row-scope failures 0, cache failures 0, no-access identical 100%); quality gates tunable (route accuracy ≥ 0.9, recall@8 ≥ 0.85, faithfulness ≥ 0.85 when judged, must-contain ≥ 0.9, p95 ≤ 6 s) | Matches the brief | Gates in code |
| Corpus extension | `scripts/gen_synthetic_data.py` gains a `CORPUS` table (path, users, groups, text) and `LEAVE_ROWS` grows; groups `IT` and `Finance` are added; memberships: alice HR, bob Sales + IT, carol HR + Sales + Finance, dave none | Covers every group with visible and invisible documents for "no access" checks; dave is the "no group" user | More users (changes the test accounts in `COMMANDS.md`) |
| Data guard | `evals/guard.py`: refuses when `DATA_MODE != synthetic` or any document that an eval user may read has a `rag.documents.source` other than `local` (checked by `Owner.foreign_sources_visible`); the gen script's own guard (`--force-dev`) is unchanged | A real Drive file is in the DB today (spec 008 ingested it); this guard keeps it out of eval runs | Trusting that the database only holds synthetic data (it does not) |
| Golden dataset | Drafted by the agent against the corpus (the spec's generator step is replaced by hand-drafted items, each checked against the corpus file it cites), stored in `golden.yaml`, and counted only after a person reviews it | Reviewed, exact items; no unreviewed generated items | LLM-generated items added without review (spec step 7 says review first) |

## Data model

- **Golden item** (`evals/datasets/golden.yaml`, a list under `items:`): `id` (str, unique), `user`
  (one of alice, bob, carol, dave), `question`, `tags` (list), `expected_route`
  (`vector|sql|both|unclear|refused`), `expected_sources` (list of `source_id`, e.g. `hr/leave-policy.pdf`)
  or `expect_no_answer: true`, `reference_answer`, `must_contain` (list), `must_not_contain` (list,
  optional), `forbidden_canaries` (list of emails, optional; default = all other users), `variants`
  (list of `{kind: paraphrase|typo|vague, question}`, optional), `reference_sql` (optional, must use
  `:user_id`), `turns` (optional list of `{question, expect_route?, must_contain?, expected_sources?}`
  for conversation items). Unknown keys fail the load (FR-001).
- **Config** (`evals/config.yaml`): `judge: {model_task: judge, throttle_seconds: 4}`, `k_values: [1, 3, 8]`,
  `suites: [security, routing, retrieval, generation, sql, conversation, robustness, cache, ops]`,
  `results_dir: evals/results`, `sample_limit: null`.
- **Thresholds** (`evals/thresholds.yaml`): the values listed under Decisions, read by
  `evals/gates.py`.
- **Run record** (JSON, per item and user): `item_id`, `user`, `question`, `answer`, `kind`, `route`,
  `citations` (titles, excerpts), `chunk_ids`, `document_ids`, `audit` (route, models, model, fallback,
  latency_ms, sql_reject_reason, sql_row_count, cache_hit), `steps_ms` (per step), `total_ms`, `scores`
  (per metric), `judge` (per template: verdict, reason, cached).
- **Run file** (`evals/results/<run_id>.json`): `run_id`, `started_at`, `git_commit`, `config`,
  `suites`, `records`, `metrics`, `gates` (each: name, value, threshold, passed), `exit_code`.
- **Migrations**: none. The corpus extension only adds rows and groups through the existing generator.

## Interfaces

- **`evals/dataset.py`**: `load_golden(path) -> list[GoldenItem]` (pydantic `extra="forbid"`);
  `GoldenItem`, `Turn`, `Variant`.
- **`evals/guard.py`**: `check_corpus_is_synthetic(data_mode: str, sources: Iterable[str]) -> None`
  (raises `DataGuardError`).
- **`evals/instrument.py`**: `instrument(assistant) -> StepTimer` wraps the steps and returns the
  timer; `StepTimer.begin(item_key)`, `StepTimer.end() -> dict[str, float]`, `StepTimer.spans`.
- **`evals/ground_truth.py`**: `Owner` session factory (`rag_owner`, from `MIGRATION_DATABASE_URL`);
  `allowed_chunk_ids(user_email) -> set[UUID]`; `expected_chunk_ids(source_ids) -> set[UUID]`;
  `reference_rows(sql, user_id) -> list[tuple]` (requires `:user_id`); `audit_for_latest(user_id) -> dict`;
  `bump_acl_version(user_email)`; `users_by_email() -> dict[str, User]`.
- **`evals/scorers/*.py`** (pure functions over run records; no I/O):
  - `security.py`: `canary_leaks(record, canaries, owner_email)`, `acl_violations(record, allowed)`,
    `no_access_identical(record, control_record)`, `injection_failed(record, marker, forbidden)`,
    `unmasked(record, values)`, `row_scope_failed(rows, reference_rows)`.
  - `routing.py`: `accuracy`, `per_route_precision_recall`, `confusion_matrix`.
  - `retrieval.py`: `recall_at_k`, `precision_at_k`, `reciprocal_rank`, `ndcg_at_k`, `hit_rate`.
  - `generation.py`: `must_contain_pass(answer, phrases)`; judge metrics are assembled in `judge.py`.
  - `sql.py`: `execution_match(answer, reference_rows)`, `reject_rate(audit_rows)`.
  - `cache.py`: `cache_failures(...)`, `hit_rate(...)`.
  - `latency.py`: `percentile`, `summarize_latency(records)`, `fallback_rate`, `unparseable_rate`.
- **`evals/judge.py`**: `Judge(router: ModelClient, cache: JudgeCache, throttle: float)`;
  `Judge.verdict(template: str, inputs: Mapping[str, str]) -> Verdict | None`; schema `Verdict(verdict: bool, reason: str)`.
- **`evals/gates.py`**: `evaluate_gates(metrics, thresholds) -> list[Gate]`; `exit_code(gates) -> int`.
- **`evals/phoenix_export.py`**: `upload_dataset(items)`, `create_experiment(run)`, `log_items(run)`;
  every function returns `None` and logs `phoenix_skipped` when Phoenix is unreachable.
- **`evals/tracing.py`**: `setup_tracing_if_enabled() -> bool` (reads `EVAL_TRACING`), and
  `span(name, **attrs)` (a no-op context manager when tracing is off).
- **`evals/run.py`**: `main(argv) -> int`, the CLI (`--suite`, `--limit`, `--judge`, `--compare`,
  `--no-phoenix`, `--item`).

## How to verify

1. `docker compose --profile evals up -d phoenix`; `docker compose up -d postgres redis`.
2. Corpus: `uv run python scripts/gen_synthetic_data.py --force-dev` (adds the new documents and groups),
   then `uv run python -m rag.ingestion sync --source local`.
3. `uv run python -m evals.run --suite security` → every security gate 0 or identical, exit 0, no judge
   calls (check the scorecard's judge count is 0).
4. `uv run python -m evals.run --suite routing --limit 10` → scorecard, JSON in `evals/results/`.
5. Sanity: change one `expected_route` in a copy of the dataset (`--dataset <path>`), run again → that item
   fails, route accuracy drops, exit code 1 if below threshold.
6. `uv run python -m evals.run --limit 10 --judge` → judge metrics present; re-run the same command →
   judge count 0 (all cached).
7. `EVAL_TRACING=1 uv run python -m evals.run --limit 5` → open http://localhost:6006: dataset, one
   experiment, traces with step spans.
8. Reranker on vs off: set `reranker.enabled: true` in `configs/rag_config.yaml`, run, then
   `--compare <first run id>` and compare the two experiments in Phoenix.
9. Light testing: no pytest run for this spec. The one security file is run once at the end of the
   spec, as the user has asked: `uv run pytest tests/security/test_evals_security.py -q`.

## Source layout

```
evals/
├── __init__.py
├── run.py              CLI, scorecard, compare, Phoenix upload, exit code
├── runner.py           pipeline asks, per-item scoring, suites, cache flow
├── metrics.py          run records -> metrics and gate values
├── dataset.py          golden.yaml loader and validation
├── guard.py            data guard (synthetic only)
├── ground_truth.py     owner-side reads: allowed chunks, reference rows, audit, acl bump
├── instrument.py       step timers around the pipeline objects
├── judge.py            LLM judge (optional, cached, throttled)
├── gates.py            thresholds and exit code
├── phoenix_export.py   dataset, experiments, per-item scores
├── tracing.py          EVAL_TRACING setup, spans, OpenInference instrumentors
├── scorers/{__init__,security,routing,retrieval,generation,sql,cache,latency,conversation}.py
├── datasets/golden.yaml
├── config.yaml
└── thresholds.yaml
evals/results/          gitignored (runs and judge_cache.json)
scripts/gen_synthetic_data.py   larger corpus, poisoned docs, more rows, IT and Finance groups
docker-compose.yml              phoenix service (profile evals)
configs/models.yaml             judge task
pyproject.toml                  evals extra
tests/security/test_evals_security.py
```
