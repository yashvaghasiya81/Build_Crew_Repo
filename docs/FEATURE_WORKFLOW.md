# Feature workflow: what to type in Claude Code

Every feature on the roadmap in `docs/product-brief.md` gets one spec folder with **3 files**:

```
specs/<NNN-feature>/
├── spec.md    WHAT it must do   (/speckit-specify)
├── plan.md    HOW we build it   (/speckit-plan)
└── tasks.md   STEPS to do it    (/speckit-tasks), ticked off by /speckit-implement
```

The example is `003-document-route`; use the roadmap row id of your feature.
Subagents are switched off for now: every step runs in the main Claude Code session.

---

### 1. Spec (WHAT)
```
/speckit-specify 003-document-route — use the roadmap row in docs/product-brief.md. 3-file rule: write only spec.md
```
Read `spec.md`. Change anything in plain words, e.g. `In spec.md, drop the reranker from scope`.

### 2. Plan (HOW)
```
/speckit-plan for specs/003-document-route
```
Writes `plan.md` with 4 sections: Decisions, Data model, Interfaces, How to verify.
Read it and ask for changes if you disagree with a decision.

### 3. Tasks (STEPS)
```
/speckit-tasks for specs/003-document-route
```
Writes `tasks.md`: T001, T002… in order. Then:
```
Set the Status in specs/003-document-route/spec.md to In Progress
```

### 4. Build
```
/speckit-implement for specs/003-document-route
```
Claude works through `tasks.md` and ticks each task. To build only part of it:
```
/speckit-implement for specs/003-document-route — only tasks T001 to T010
```

### 5. Finish
```
Set specs/003-document-route status to Implemented and mark 003 done in docs/product-brief.md
```

---

## Cheat sheet

| # | Type in Claude Code |
|---|---|
| 1 | `/speckit-specify 003-document-route — use the roadmap row in docs/product-brief.md. 3-file rule: write only spec.md` |
| 2 | `/speckit-plan for specs/003-document-route` |
| 3 | `/speckit-tasks for specs/003-document-route` → set Status In Progress |
| 4 | `/speckit-implement for specs/003-document-route` |
| 5 | Set Status Implemented, mark it done in `docs/product-brief.md` |

## If something goes wrong
| Situation | Type |
|---|---|
| Claude creates `research.md`, `data-model.md`, `quickstart.md`, `contracts/` or `checklists/` | `3-file rule: move that into plan.md and delete the file` |
| A decision in the plan is wrong | `In plan.md, change <decision> to <new choice>, then update tasks.md` |
| A behavior needs to change later | `Update specs/<NNN>/spec.md for this change, then update plan.md, tasks.md and the code` |
| A task is done but not ticked | `Tick T0xx in specs/<NNN>/tasks.md` |
