---

description: "Task list for the HR assistant UI/UX redesign"
---

# Tasks: HR assistant UI/UX redesign (website and widget, one shared look)

**Input**: `specs/011-hr-ui-redesign/` (spec.md, plan.md)

**Tests**: LIGHT MODE. No security invariant is touched, so no new test tasks; the existing
security suite and the spec checks run once at the end (T020). Verification is manual (plan.md
"How to verify").

**Organization**: Tasks are grouped by user story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: US1 login page, US2 chat page, US3 widget alignment

---

## Phase 1: Setup

- [X] T001 Add `@fontsource-variable/inter` to frontend/website/package.json (`npm install`) and import it in frontend/website/src/main.tsx; set the page `<title>` to "Cubex HR" in frontend/website/index.html

---

## Phase 2: Foundational (blocks all stories)

- [X] T002 Create frontend/website/src/tokens.css with the plan.md Data model "Design tokens" (colors, dark overrides, type scale, radii, spacing) declared on `:root, :host`, plus base focus ring and reduced-motion rules (FR-001 – FR-005)
- [X] T003 [P] Create frontend/website/src/brand.ts per plan.md Interfaces: `PRODUCT_NAME`, `EXAMPLE_QUESTIONS`, `sourceLabel(kind)` (FR-006), `greetingName(email)` (FR-013) and the shared message strings (sign-in refused, unreachable, session ended, try again)
- [X] T004 [P] Create frontend/website/src/icons.tsx from frontend/widget/src/icons.tsx and add the Cubex HR logo mark (`LogoMark`) as an inline SVG
- [X] T005 Update frontend/website/src/api.ts: `login()` throws `LoginRefused` for 400/401 and `ServiceUnavailable` for network failure or 5xx; keep `chat()`, `logout()`, `Unauthorized` unchanged (FR-009, FR-010)

---

## Phase 3: User Story 1 - Sign in to the HR portal (Priority: P1) 🎯 MVP

**Goal**: the split login page from the reference image.

**Independent Test**: plan.md "How to verify" step 4.

- [X] T006 [US1] Create frontend/website/src/Login.tsx: white card, left half with logo + "Cubex HR", "Welcome back" heading, subtitle, labeled Work email / Password inputs (`autocomplete` set, paste allowed), eye show/hide button, full-width "Sign in" button with busy state, error message under the form with `role="alert"` that receives focus, email kept and password cleared on failure, footer "© 2026 Cubex HR"; right half rounded indigo panel with headline, supporting line and a sample answer preview (FR-007 – FR-011)
- [X] T007 [US1] Rewrite frontend/website/src/App.tsx: token, email and one-shot `notice` in React state only; render Login (showing `notice` when set) or ChatPage; logout and `onUnauthorized` clear state and set the session-ended notice for 401 (FR-020; spec 010 FR-017, FR-018)
- [X] T008 [US1] Write login styles in frontend/website/src/styles.css: two-column grid at ≥ 900 px, panel hidden below 900 px, full-screen card on phones, 44 px controls, 16 px inputs (FR-005, FR-007)

**Checkpoint**: the login page works and looks like the reference.

---

## Phase 4: User Story 2 - Chat page (Priority: P1)

**Goal**: a real-looking HR chat page.

**Independent Test**: plan.md "How to verify" steps 5 – 6.

- [X] T009 [US2] Create frontend/website/src/ChatPage.tsx: top bar (logo, "Cubex HR", initial avatar + email, "New chat", "Log out"); greeting with `greetingName` and three example questions; messages as text nodes only; typing indicator; answer cards with collapsible "Sources (n)" and `sourceLabel` tags; Copy → "Copied" when the clipboard is available; error with "Try again"; auto-scroll to new messages; docked auto-growing textarea with Enter / Shift+Enter and a labeled send button (FR-012 – FR-019; spec 010 FR-016)
- [X] T010 [US2] Add chat page styles to frontend/website/src/styles.css: full-height layout, white top bar, 720 px column, answer cards, tint question bubbles, tags (Policy document = indigo tint, Your records = green), typing dots, docked composer, phone layout and long-word wrapping (FR-014, FR-002 – FR-005)
- [X] T011 [US2] Delete the old card UI leftovers (unused classes/components) from frontend/website/src/App.tsx and frontend/website/src/styles.css

**Checkpoint**: website complete (US1 + US2).

---

## Phase 5: User Story 3 - Widget looks and speaks like the portal (Priority: P2)

**Goal**: same tokens, labels, tags and messages in the widget.

**Independent Test**: plan.md "How to verify" step 7.

- [X] T012 [P] [US3] Copy frontend/website/src/tokens.css and frontend/website/src/brand.ts to frontend/widget/src/ unchanged, and the `LogoMark` into frontend/widget/src/icons.tsx (FR-001)
- [X] T013 [US3] Import tokens.css into the widget's Shadow DOM style (frontend/widget/src/embed.tsx) and rewrite frontend/widget/src/styles.css to use the shared variables (keep `bc-` classes, system font stack, `data-primary-color` override)
- [X] T014 [US3] Update frontend/widget/src/api.ts with `LoginRefused` / `ServiceUnavailable` as in T005, and frontend/widget/src/App.tsx: default title `PRODUCT_NAME`, logo in the header, "Welcome back" login with "Work email" label and the shared error and session-ended messages (FR-008 – FR-010, FR-020)
- [X] T015 [US3] Update frontend/widget/src/Chat.tsx to use `EXAMPLE_QUESTIONS`, `sourceLabel` and the "Try again" wording from brand.ts (FR-006, FR-018)
- [X] T016 [P] [US3] Update frontend/widget/index.html demo page title/attributes to "Cubex HR"

**Checkpoint**: website and widget side by side look and read the same.

---

## Phase 6: Polish & cross-cutting

- [X] T017 Build both projects (`npm run build` in frontend/website and frontend/widget); widget.js under 60 KB gzip (SC-006)
- [X] T018 Verify `diff` shows tokens.css and brand.ts identical in both projects (SC-005)
- [X] T019 Walk through plan.md "How to verify" steps 3 – 8 in headless Chrome against a fake API (screenshots at 1440 px and 360 px, light and dark), fix anything found
- [X] T020 Run `uv run pytest tests/security tests/unit/test_spec_structure.py tests/unit/test_spec_coverage.py -q`; update SETUP.md (Cubex HR name, new login) and set spec.md **Status** to Implemented

---

## Dependencies & Execution Order

- Setup (T001) → Foundational (T002 – T005) → US1 (T006 – T008) → US2 (T009 – T011) → US3 (T012 – T016) → Polish (T017 – T020).
- US2 depends on US1 only through App.tsx (T007). US3 depends on T002 – T004 (files it copies), not on US1/US2 pages.

## Parallel Opportunities

- T003 and T004 (different new files) alongside T002.
- T012 and T016 within US3.
- US3 can start once Phase 2 is done, in parallel with US1/US2.

## Implementation Strategy

1. MVP: Phases 1 – 3 (new login page on the website).
2. Add US2 (chat page), check the website end to end.
3. Add US3 (widget alignment), then Polish.
