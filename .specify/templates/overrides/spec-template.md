# Feature Specification: [FEATURE NAME]

**Feature Branch**: `[###-feature-name]`

**Created**: [DATE]

**Status**: Draft

<!--
  BUILD_CREW 3-FILE RULE: the spec folder holds ONLY spec.md, plan.md and tasks.md. Do NOT create
  checklists/ (no separate checklist file). Status is exactly one of:
  Draft | In Progress | Implemented. tests/unit/test_spec_structure.py enforces both in CI.
-->

**Input**: User description: "$ARGUMENTS"

## User Scenarios & Testing *(mandatory)*

<!--
  IMPORTANT: User stories should be PRIORITIZED as user journeys ordered by importance.
  Each user story/journey must be INDEPENDENTLY TESTABLE - meaning if you implement just ONE of them,
  you should still have a viable MVP (Minimum Viable Product) that delivers value.

  Assign priorities (P1, P2, P3, etc.) to each story, where P1 is the most critical.
  Think of each story as a standalone slice of functionality that can be:
  - Developed independently
  - Tested independently
  - Deployed independently
  - Demonstrated to users independently
-->

### User Story 1 - [Brief Title] (Priority: P1)

[Describe this user journey in plain language]

**Why this priority**: [Explain the value and why it has this priority level]

**Independent Test**: [Describe how this can be tested independently - e.g., "Can be fully tested by [specific action] and delivers [specific value]"]

**Acceptance Scenarios**:

1. **Given** [initial state], **When** [action], **Then** [expected outcome]
2. **Given** [initial state], **When** [action], **Then** [expected outcome]

---

### User Story 2 - [Brief Title] (Priority: P2)

[Describe this user journey in plain language]

**Why this priority**: [Explain the value and why it has this priority level]

**Independent Test**: [Describe how this can be tested independently]

**Acceptance Scenarios**:

1. **Given** [initial state], **When** [action], **Then** [expected outcome]

---

### User Story 3 - [Brief Title] (Priority: P3)

[Describe this user journey in plain language]

**Why this priority**: [Explain the value and why it has this priority level]

**Independent Test**: [Describe how this can be tested independently]

**Acceptance Scenarios**:

1. **Given** [initial state], **When** [action], **Then** [expected outcome]

---

[Add more user stories as needed, each with an assigned priority]

### Edge Cases

<!--
  ACTION REQUIRED: The content in this section represents placeholders.
  Fill them out with the right edge cases.
-->

- What happens when [boundary condition]?
- How does system handle [error scenario]?

## Requirements *(mandatory)*

<!--
  ACTION REQUIRED: The content in this section represents placeholders.
  Fill them out with the right functional requirements.
-->

### Functional Requirements (EARS)

<!--
  Build_Crew rule: write every requirement in EARS form (Easy Approach to Requirements Syntax).
  One requirement = one testable sentence. LIGHT TESTING (.claude/rules/testing.md): only
  security-invariant requirements name a test, in tests/security/, tagged
  @pytest.mark.spec("<NNN>", "FR-###"); other FRs write "Test: manual / smoke". Status goes
  Draft -> In Progress -> Implemented; once Implemented, tests/unit/test_spec_coverage.py fails
  CI only if a tests/security/ FR has no tagged test.

  EARS patterns:
    Ubiquitous:     THE SYSTEM SHALL <response>.
    Event-driven:   WHEN <trigger>, THE SYSTEM SHALL <response>.
    State-driven:   WHILE <state>, THE SYSTEM SHALL <response>.
    Unwanted:       IF <bad condition>, THEN THE SYSTEM SHALL <response>.
    Optional:       WHERE <feature is enabled>, THE SYSTEM SHALL <response>.
-->

- **FR-001**: WHEN [trigger], THE SYSTEM SHALL [response]. — *Test*: `tests/unit/<module>/test_<x>.py::test_<name>`
- **FR-002**: IF [bad condition], THEN THE SYSTEM SHALL [safe response]. — *Test*: `tests/security/test_<x>.py::test_<name>`
- **FR-003**: THE SYSTEM SHALL [always-true behavior]. — *Test*: [path::name]

*Example of marking unclear requirements:*

- **FR-004**: WHEN a user logs in, THE SYSTEM SHALL authenticate them via [NEEDS CLARIFICATION: auth method not specified]

### Security Invariants Touched *(mandatory for access/, retrieval/, sql/, cache/, guardrail/)*

<!--
  List which invariants from .claude/rules/security.md this feature touches, and give each one an
  "Unwanted behavior" EARS requirement with a test in tests/security/. Delete rows that don't apply;
  write "None" only if the feature touches no user data at all.
-->

| # | Invariant (`.claude/rules/security.md`) | EARS requirement | Test (`tests/security/…`) |
|---|---|---|---|
| 1 | Identity from JWT `sub` only; groups from DB | IF a token carries group claims, THEN THE SYSTEM SHALL ignore them. | [path::name] |
| 3 | `chunks` filtered in app query AND by RLS | IF a user is not in `allowed_users`/`allowed_groups`, THEN THE SYSTEM SHALL return no such chunk. | [path::name] |
| 6 | "No access" looks the same as "no data" | IF a user asks about data they can't see, THEN THE SYSTEM SHALL answer exactly as if no data existed. | [path::name] |

### Data Policy

- Data used by this feature: [synthetic only / may include real data]
- LLM calls made: [none / task names from `configs/models.yaml`]

### Key Entities *(include if feature involves data)*

- **[Entity 1]**: [What it represents, key attributes without implementation]
- **[Entity 2]**: [What it represents, relationships to other entities]

## Success Criteria *(mandatory)*

<!--
  ACTION REQUIRED: Define measurable success criteria.
  These must be technology-agnostic and measurable.
-->

### Measurable Outcomes

- **SC-001**: [Measurable metric, e.g., "Users can complete account creation in under 2 minutes"]
- **SC-002**: [Measurable metric, e.g., "System handles 1000 concurrent users without degradation"]
- **SC-003**: [User satisfaction metric, e.g., "90% of users successfully complete primary task on first attempt"]
- **SC-004**: [Business metric, e.g., "Reduce support tickets related to [X] by 50%"]

## Assumptions

<!--
  ACTION REQUIRED: The content in this section represents placeholders.
  Fill them out with the right assumptions based on reasonable defaults
  chosen when the feature description did not specify certain details.
-->

- [Assumption about target users, e.g., "Users have stable internet connectivity"]
- [Assumption about scope boundaries, e.g., "Mobile support is out of scope for v1"]
- [Assumption about data/environment, e.g., "Existing authentication system will be reused"]
- [Dependency on existing system/service, e.g., "Requires access to the existing user profile API"]
