---

description: "Task list for the two platforms: Cubegle Assistant website and CubexHR HRMS"
---

# Tasks: Two platforms — Cubegle Assistant website and CubexHR HRMS with the chatbot inside

**Input**: `specs/012-hrms-two-platforms/` (spec.md, plan.md)

**Tests**: LIGHT MODE. No security invariant is touched, so no new test tasks; the existing
security suite and the spec checks run once at the end (T020). Verification is manual (plan.md
"How to verify").

**Organization**: Tasks are grouped by user story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: US1 website rename, US2 HRMS sign-in + Dashboard, US3 My profile, US4 chatbot inside the HRMS

---

## Phase 1: Setup

- [X] T001 Add `@fontsource-variable/inter` to frontend/widget/package.json (`npm install`); it is imported only by the HRMS entry, not by src/embed.tsx

---

## Phase 2: Foundational (blocks all stories)

- [X] T002 Rename the assistant in frontend/website/src/brand.ts: `PRODUCT_NAME = "Cubegle Assistant"`, neutral wording in `TEXT` (sign-in hint, placeholder, typing, empty intro, unreachable) and `greeting()` ("how can I help?"); copy it unchanged to frontend/widget/src/brand.ts (FR-001, FR-016)

---

## Phase 3: User Story 1 - Cubegle Assistant website (Priority: P1) 🎯 MVP

**Goal**: the website is "Cubegle Assistant" everywhere. **Independent Test**: plan.md step 4.

- [X] T003 [US1] Set `<title>Cubegle Assistant</title>` in frontend/website/index.html and replace any remaining "Cubex HR" / HR-portal wording in frontend/website/src/Login.tsx and frontend/website/src/ChatPage.tsx (FR-001, FR-002)

**Checkpoint**: website renamed; behavior unchanged.

---

## Phase 4: User Story 2 - CubexHR sign-in and Dashboard (Priority: P1)

**Goal**: the HRMS host page on :5174. **Independent Test**: plan.md step 5.

- [X] T004 [P] [US2] Create frontend/widget/src/hrms/sample.ts with the plan.md Data model "Sample employee" values and helpers `initials(name)` and `dayGreeting(date)` (FR-005, FR-009)
- [X] T005 [P] [US2] Create frontend/widget/src/hrms/icons.tsx (inline SVG: grid, user, folder, calendar, clock, inbox, chevron, bell, help, sun, logout, menu, fingerprint, check, laptop, phone, logo cube)
- [X] T006 [US2] Create frontend/widget/src/hrms/hrms.css: dark palette from spec Design Direction, `hr-` classes for sign-in, sidebar, top bar, cards, avatar, attendance, profile, coming soon; < 900 px sidebar as drawer and one-column cards; reduced motion (FR-010)
- [X] T007 [US2] Create frontend/widget/src/hrms/SignIn.tsx: CubexHR logo, labeled Work email / Password, show/hide, busy button, refused / unreachable / session-ended messages from `TEXT` via `api.login` (FR-003)
- [X] T008 [US2] Create frontend/widget/src/hrms/Shell.tsx: sidebar (Me / Attendance / Leave items per FR-004, current item pill, employee name + designation at the bottom, menu toggle on phones) and top bar (date, page title, theme-free role "Employee", initials avatar, Log out) (FR-004, FR-010)
- [X] T009 [US2] Create frontend/widget/src/hrms/Dashboard.tsx: greeting card (avatar with online dot, "Good morning/afternoon/evening, Name!", date, employee line) and attendance card (clock ticking each second, shift progress, Punch in / Punch out dial, Punched in / out / Worked today tiles, last 5 working days) (FR-005, FR-006)
- [X] T010 [P] [US2] Create frontend/widget/src/hrms/ComingSoon.tsx (FR-008)
- [X] T011 [US2] Create frontend/widget/src/hrms/HrmsApp.tsx (token, email, notice, page, punch state in React state only; SignIn ↔ Shell) and frontend/widget/src/hrms/main.tsx (Inter import, hrms.css, mount); rewrite frontend/widget/index.html as the CubexHR page loading `src/hrms/main.tsx` and the embed script (FR-003, FR-004)

**Checkpoint**: HRMS sign-in and Dashboard work (chatbot still has its own login until US4).

---

## Phase 5: User Story 3 - My profile (Priority: P2)

**Goal**: profile page as in profile.png. **Independent Test**: plan.md step 5 (profile part).

- [X] T012 [US3] Create frontend/widget/src/hrms/Profile.tsx: indigo ID card with lanyard, initial avatar, name, designation, Department / Employee ID / Joined / Type tiles and phone; Details panel (two columns, name and work email from the session); Projects panel; and route it from HrmsApp.tsx (FR-007)

---

## Phase 6: User Story 4 - Chatbot inside CubexHR with one sign-in (Priority: P1)

**Goal**: no second login; logout/401 sign out both. **Independent Test**: plan.md steps 6 – 8.

- [X] T013 [US4] Add the host-session store and `window.BuildCrewWidget = { setSession, clearSession }` to frontend/widget/src/embed.tsx; read `data-host-session` and pass `hostMode` to App (plan.md Interfaces)
- [X] T014 [US4] Update frontend/widget/src/App.tsx: in host mode subscribe to the host session; no launcher or panel without one; no login form; hide the panel's Log out; on 401 clear and call `onSignedOut`; on `clearSession` close the panel and drop the conversation; non-host mode unchanged (FR-011 – FR-015)
- [X] T015 [US4] In frontend/widget/src/hrms/HrmsApp.tsx call `setSession` after sign-in with `onSignedOut` → session-ended notice, and `clearSession` on Log out (after `api.logout`) and on any HRMS 401; add `data-host-session` to the embed script in frontend/widget/index.html (FR-011, FR-013, FR-014)
- [X] T016 [P] [US4] Update frontend/widget/src/embed.tsx header comment and SETUP.md with the `data-host-session` attribute and the `window.BuildCrewWidget` API (SC-001)

**Checkpoint**: one sign-in in CubexHR covers the chatbot.

---

## Phase 7: Polish & cross-cutting

- [X] T017 Build both projects (`npm run build` in frontend/widget and frontend/website); widget.js under 60 KB gzip (SC-006)
- [X] T018 `diff` frontend/website/src/brand.ts and tokens.css against frontend/widget/src: identical
- [X] T019 Walk through plan.md "How to verify" steps 4 – 9 (headless browser screenshots at 1440 px and 360 px against the running API), fix anything found
- [X] T020 Run `uv run pytest tests/security tests/unit/test_spec_structure.py tests/unit/test_spec_coverage.py -q`; update spec 010/006 Assumptions that mention the demo page or "Cubex HR" name; set spec.md **Status** to Implemented

---

## Dependencies & Execution Order

- Setup (T001) → Foundational (T002) → US1 (T003) → US2 (T004 – T011) → US3 (T012) → US4 (T013 – T016) → Polish (T017 – T020).
- US1 depends only on T002. US3 and US4 depend on US2's HrmsApp/Shell (T008, T011). T013 → T014 → T015.

## Parallel Opportunities

- T004, T005, T010 (separate new files) at the start of US2.
- US1 (website) in parallel with US2 (widget folder).
- T016 alongside T014/T015.

## Implementation Strategy

1. MVP: Phases 1 – 3 (website renamed) and Phase 4 (HRMS with Dashboard).
2. Add US4 (one sign-in for the chatbot), then US3 (profile).
3. Polish and verify.
