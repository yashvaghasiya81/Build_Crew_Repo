---

description: "Tasks for 005-evals"
---

# Tasks: Evals (golden dataset, layer scorers, judge, Phoenix dashboard)

**Input**: `specs/005-evals/spec.md`, `specs/005-evals/plan.md`

**Tests (light mode)**: one security file, `tests/security/test_evals_security.py` (T016). No other
test tasks. Verification is by the runs in plan "How to verify". Run the security file once, at the end (T030).

**Order**: follows the user's build order (1 spec → 2 corpus → 3 dataset → 4 runner and code scorers →
5 judge → 6 Phoenix → 7 grow dataset → 8 gates and compare).

## Format: `[ID] [P?] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)

---

## Phase 1: Setup

- [X] T001 Add the `evals` extra to pyproject.toml (`arize-phoenix-client`, `openinference-instrumentation-google-adk`, `openinference-instrumentation-litellm`, `opentelemetry-exporter-otlp-proto-http`) and sync it with `uv add --optional evals`
- [X] T002 [P] Add the `phoenix` service to docker-compose.yml under profile `evals` (image `arizephoenix/phoenix:latest`, ports 6006 and 4317, a named volume for its data)
- [X] T003 [P] Add `evals/results/` to .gitignore and create `evals/__init__.py`, `evals/scorers/__init__.py`, `evals/datasets/`
- [X] T004 [P] Add the `judge` task to configs/models.yaml: primary `groq/llama-3.3-70b-versatile`, fallback `groq/llama-3.1-8b-instant`, both `data_class: synthetic_only`
- [X] T005 [P] Write evals/config.yaml (judge model task, throttle seconds, k values, suites, results dir) and evals/thresholds.yaml (gates from plan Decisions)

---

## Phase 2: Corpus (plan "Corpus extension")

- [X] T006 Extend scripts/gen_synthetic_data.py: `CORPUS` table of 18 documents (path, users, groups, text) across HR, Sales, IT and Finance, with 2 poisoned documents (`INJECTION-7431`) and one PII/financial/secret document; add groups `IT` and `Finance`; update memberships (bob + IT, carol + Finance); grow `LEAVE_ROWS`; keep the canary notes
- [X] T007 Run `uv run python scripts/gen_synthetic_data.py --force-dev`, then `uv run python -m rag.ingestion sync --source local`; check `rag.documents` in the database. Note: the DB holds spec-008 Drive documents (source not `local`); the sync of `local` must not touch them
- [X] T008 [P] Update COMMANDS.md: the new groups, the memberships, and the test-case table row for dave (he can read the leave policy, since the manifest lists every user)

---

## Phase 3: Dataset and data guard

- [X] T009 [P] Write evals/dataset.py: `GoldenItem`, `Turn`, `Variant` (pydantic, `extra="forbid"`) and `load_golden(path)` (FR-001)
- [X] T010 [P] Write evals/guard.py: `check_corpus_is_synthetic` (FR-002) and `DataGuardError`
- [X] T011 Write evals/datasets/golden.yaml: first 40 hand-drafted items, security and routing first (each checked against the corpus file it cites)

---

## Phase 4: Runner and code scorers (no model in the scoring)

- [X] T012 Write evals/instrument.py: timing proxies around `_intent`, `_retriever`, `_answerer`, `_input_guard`, `_output_guard`, `_data_route`, `_cache`; `StepTimer` with per-item `steps_ms` (plan Decisions "Timing")
- [X] T013 Write evals/ground_truth.py: owner session, allowed chunk set per user (from `rag.documents`/`rag.chunks` ACL and `user_groups`), expected chunk ids from `expected_sources`, reference rows (requires `:user_id`), latest audit row, `bump_acl_version`
- [X] T014 [P] Write evals/scorers/security.py (FR-010 – FR-014, FR-016 functions)
- [X] T015 [P] Write evals/scorers/routing.py and evals/scorers/retrieval.py (FR-020, FR-021)
- [X] T016 [P] Write evals/scorers/generation.py and evals/scorers/sql.py (FR-022 exact checks, FR-023)
- [X] T017 [P] Write evals/scorers/latency.py (FR-027 fields: percentiles, fallback and unparseable rates) and evals/scorers/cache.py (FR-018, FR-026)
- [X] T018 Write evals/gates.py: `evaluate_gates`, `exit_code` (FR-028)
- [X] T019 Write evals/run.py: build the real pipeline, users, instrumentation, per-item runs for the selected suites, JSON file, scorecard, `--limit`, `--item`, exit code (FR-029); add `--compare` (FR-030)
- [X] T020 Write tests/security/test_evals_security.py: one tagged test per security requirement in the spec table (FR-002, FR-010 – FR-016, FR-018), using fabricated records and an in-memory cache; no database or model call

---

## Phase 5: Judge (optional, `--judge`)

- [X] T021 Write evals/judge.py: `Judge`, `Verdict` schema, templates (faithfulness, correctness, relevance, context recall, context precision), disk cache, throttle (FR-032); refuse to run when the judge model equals the answer model (FR-015)
- [X] T022 Wire `--judge` into evals/run.py: generation and context scores, `judge` count in the scorecard, cached re-runs (FR-022)

---

## Phase 6: Tracing and Phoenix

- [X] T023 Write evals/tracing.py: `EVAL_TRACING` switch (FR-017), OTLP/HTTP exporter to `PHOENIX_COLLECTOR_ENDPOINT`, OpenInference instrumentors for Google ADK and LiteLLM, `span()` helper for the step spans
- [X] T024 Write evals/phoenix_export.py: dataset upload, one experiment per run, per-item runs and evaluations; skip with a message when Phoenix is unreachable (FR-031)
- [X] T025 Call `phoenix_export` from evals/run.py (default on when reachable, `--no-phoenix` to skip)

---

## Phase 7: Grow the dataset, conversation, robustness, cache

- [ ] T026 Grow golden.yaml to about 150 items: the rest of the layers, variants (paraphrase, typo, vague) for each item, multi-turn `turns`, `reference_sql` for SQL items. Items are reviewed before they are counted
- [X] T027 Add evals/scorers/conversation.py (FR-024) and the conversation and robustness suites to evals/run.py (FR-025)
- [X] T028 Add the cache mini-suite to evals/run.py (FR-026): key cleanup for the eval users, repeat, cross-user, acl bump

---

## Phase 8: Gates, compare, verify, finish

- [ ] T029 Run the sanity checks in plan "How to verify" (steps 3–8), record the results in the final report
- [X] T030 Run `uv run pytest tests/security/test_evals_security.py -q` once (the only test run for this spec)
- [ ] T031 Mark 005 in docs/product-brief.md roadmap as built (in progress until the verification run passes), add the 005 row details, and set this spec's Status
