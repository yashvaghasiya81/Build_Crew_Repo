# Feature Specification: Model gateway

**Feature Branch**: `model-gateway`

**Created**: 2026-12-22

**Status**: Implemented

**Input**: User description: "4 providers together (Mistral, NVIDIA, Gemini, Groq) like a model gateway: heavy requests,
parallel requests and SQL go to different models, so 6 to 20 people can ask at the same time on free keys; a few seconds
of delay is OK; see it in the dashboards."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Many people ask at once (Priority: P1)

Six to twenty people ask at the same moment. Each gets an answer; some wait a few seconds longer.

**Independent Test**: `scripts/parallel_chat_check.py --users 6` gets 6 answers.

**Acceptance Scenarios**:

1. **Given** one model is at its limit, **When** a question arrives, **Then** another model answers it at once.
2. **Given** every model is at its minute limit, **When** a question arrives, **Then** it waits and is then answered.
3. **Given** every model is used up for the day, **When** a question arrives, **Then** the user reads "Many people are
   asking right now. Please try again in a minute.", not a generic error.

### User Story 2 - The operator sees what happens (Priority: P2)

The operator opens a page on this PC and sees each model's use against its limit, and which are resting.

### Edge Cases

- A key is missing: that provider is skipped; adding the key needs only an API restart.
- A model name is retired or a key is wrong: the model rests 10 minutes and the others carry on.
- A question is too long for a model's token limit: that model is not tried.

## Requirements *(mandatory)*

### Functional Requirements (EARS)

- **FR-001**: WHEN a task needs a model, THE SYSTEM SHALL try the task's models in the order of `configs/models.yaml`,
  sharing the load between models marked `share`, and moving to the next one on an error, a timeout or an unusable reply.
  — *Test*: live check
- **FR-002**: IF a provider has no key, THEN THE SYSTEM SHALL skip its models. — *Test*: live check
- **FR-003**: THE SYSTEM SHALL count calls per second, per minute, per day and tokens per minute against
  `configs/model_gateway.yaml`, and SHALL NOT send a call to a model that is at its limit. Day counts SHALL survive a
  restart. — *Test*: live check
- **FR-004**: WHEN a provider answers "limit reached", THE SYSTEM SHALL rest it for the time the provider gives (at most
  one hour, then look again); after three failures in a row, for 30 seconds. — *Test*: live check
- **FR-005**: WHILE every model for a task is at its limit, THE SYSTEM SHALL wait for the first free one; all model calls
  and waits of one question together SHALL stay within `question_seconds` (100). — *Test*: live check
- **FR-006**: IF no model frees up in time, THEN THE SYSTEM SHALL answer 503 with one fixed "many people are asking"
  text. — *Test*: live check
- **FR-007**: THE SYSTEM SHALL record each decision (task, model, seconds waited, attempts, outcome) as a Phoenix span
  and a log line, without question or answer text. — *Test*: live check
- **FR-008**: THE SYSTEM SHALL show the counts on `http://localhost:7880/models/`, reachable from this PC only; the
  public doors SHALL answer 404 for `/api/ops/`, and the API SHALL answer 404 without the page's header. — *Test*:
  `tests/security/test_model_gateway_security.py::test_status_is_hidden_and_holds_only_counts`
- **FR-010**: WHEN the API starts, THE SYSTEM SHALL load the injection classifier and the model client once, before it
  accepts questions. — *Test*: live check
- **FR-009**: THE startup data-policy check SHALL cover every model listed for a task, not only the first two. —
  *Test*: `tests/security/test_settings_security.py::test_real_data_is_refused_when_only_an_extra_model_is_synthetic`

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

| # | Invariant (`.claude/rules/security.md`) | Requirements | Test |
|---|---|---|---|
| 6 | "No access" = "no data" | FR-006: the busy text depends only on model limits, never on documents or rights | `test_model_gateway_security.py::test_status_is_hidden_and_holds_only_counts` |

Access rules, RLS, the SQL validator and the guardrail run in the app and the database, whichever model answers.

### Data Policy

NVIDIA's free plan may use what it receives, so it is `synthetic_only`, like Gemini and Groq. Mistral is not used: its
free plan has no API access (error 402, checked 2026-12-22). With
`DATA_MODE=real` the app refuses to start while any of them is listed.

## Success Criteria *(mandatory)*

- **SC-001**: 6 people asking at the same moment all get an answer, each within 100 seconds.
- **SC-002**: With the NVIDIA key, 20 people asking at the same moment all get an answer.
