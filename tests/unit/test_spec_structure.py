"""Spec folder structure: every specs/<NNN-feature>/ follows the 3-file rule.

Rules (see .specify/memory/constitution.md):
1. Only spec.md, plan.md and tasks.md; no other files and no subfolders.
2. spec.md exists and has the Requirements, Security Invariants Touched and Data Policy sections.
3. plan.md (when present) has the Decisions, Data model, Interfaces and How to verify sections.
4. Status matches the files: In Progress needs plan.md + tasks.md; Implemented also needs every
   tasks.md box ticked. Specs marked `**Backfill**: yes` (written after their code) skip rule 4
   and need no plan.md/tasks.md.
5. Folder names are NNN-short-name, with no duplicate numbers.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SPECS_DIR = REPO_ROOT / "specs"

ALLOWED_FILES = {"spec.md", "plan.md", "tasks.md"}
SPEC_SECTIONS = ("Requirements", "Security Invariants Touched", "Data Policy")
PLAN_SECTIONS = ("Decisions", "Data model", "Interfaces", "How to verify")
STATUSES = ("Draft", "In Progress", "Implemented")

_FOLDER = re.compile(r"^(\d{3})-[a-z0-9]+(?:-[a-z0-9]+)*$")
_STATUS = re.compile(r"^\*\*Status\*\*:\s*([A-Za-z]+(?: [A-Za-z]+)?)", re.MULTILINE)
_BACKFILL = re.compile(r"^\*\*Backfill\*\*:\s*yes\b", re.MULTILINE | re.IGNORECASE)
_OPEN_TASK = re.compile(r"^\s*[-*]\s+\[ \]", re.MULTILINE)


def _has_heading(text: str, title: str) -> bool:
    # A markdown heading (any level) that starts with the title, e.g. "### Data model (tables)".
    return re.search(rf"^#+\s+{re.escape(title)}\b", text, re.MULTILINE | re.IGNORECASE) is not None


def check_spec_folder(folder: Path) -> list[str]:
    """Return every rule violation in one spec folder (empty list = valid)."""
    problems: list[str] = []
    name = folder.name

    if not _FOLDER.match(name):
        problems.append(f"{name}: folder name must be NNN-short-name (e.g. 002-ingestion)")

    for entry in sorted(folder.iterdir()):
        if entry.is_dir():
            problems.append(f"{name}: subfolder {entry.name}/ not allowed (only spec, plan, tasks)")
        elif entry.name not in ALLOWED_FILES:
            problems.append(f"{name}: {entry.name} not allowed; put it in plan.md instead")

    spec_md = folder / "spec.md"
    if not spec_md.is_file():
        return [*problems, f"{name}: spec.md is missing"]
    spec = spec_md.read_text(encoding="utf-8")
    for section in SPEC_SECTIONS:
        if not _has_heading(spec, section):
            problems.append(f"{name}: spec.md has no '{section}' section")

    plan_md = folder / "plan.md"
    if plan_md.is_file():
        plan = plan_md.read_text(encoding="utf-8")
        for section in PLAN_SECTIONS:
            if not _has_heading(plan, section):
                problems.append(f"{name}: plan.md has no '{section}' section")

    status_match = _STATUS.search(spec)
    status = status_match.group(1) if status_match else ""
    if status not in STATUSES:
        problems.append(f"{name}: spec.md Status must be one of {', '.join(STATUSES)}")
    if _BACKFILL.search(spec) or status in ("", "Draft"):
        return problems

    tasks_md = folder / "tasks.md"
    for required in (plan_md, tasks_md):
        if not required.is_file():
            problems.append(f"{name}: Status is {status} but {required.name} is missing")
    if status == "Implemented" and tasks_md.is_file():
        open_tasks = len(_OPEN_TASK.findall(tasks_md.read_text(encoding="utf-8")))
        if open_tasks:
            problems.append(f"{name}: Status is Implemented but tasks.md has {open_tasks} open")
    return problems


def check_specs_dir(specs_dir: Path) -> list[str]:
    problems: list[str] = []
    seen: dict[str, str] = {}
    for folder in sorted(p for p in specs_dir.iterdir() if p.is_dir()):
        problems += check_spec_folder(folder)
        number = folder.name[:3]
        if number in seen:
            problems.append(f"{folder.name}: number {number} already used by {seen[number]}")
        seen.setdefault(number, folder.name)
    for stray in sorted(p for p in specs_dir.iterdir() if p.is_file()):
        problems.append(f"specs/{stray.name}: files belong inside a specs/NNN-feature/ folder")
    return problems


# --- the real repo ------------------------------------------------------------------------


def test_repo_specs_follow_the_structure_rules() -> None:
    problems = check_specs_dir(SPECS_DIR)
    assert not problems, "\n".join(problems)


# --- the checker itself, on throwaway folders ----------------------------------------------

GOOD_SPEC = """# Feature Specification: X

**Status**: {status}
{extra}
## Requirements
### Functional Requirements (EARS)
- **FR-001**: THE SYSTEM SHALL work.
### Security Invariants Touched
### Data Policy
"""

GOOD_PLAN = """# Plan
## Decisions
## Data model
## Interfaces
## How to verify
"""


def _make(
    root: Path,
    name: str = "002-ingestion",
    status: str = "Draft",
    extra: str = "",
    plan: str | None = None,
    tasks: str | None = None,
) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "spec.md").write_text(GOOD_SPEC.format(status=status, extra=extra), encoding="utf-8")
    if plan is not None:
        (folder / "plan.md").write_text(plan, encoding="utf-8")
    if tasks is not None:
        (folder / "tasks.md").write_text(tasks, encoding="utf-8")
    return folder


def test_draft_spec_alone_is_valid(tmp_path: Path) -> None:
    assert check_specs_dir(_make(tmp_path).parent) == []


def test_complete_implemented_spec_is_valid(tmp_path: Path) -> None:
    _make(
        tmp_path, status="Implemented", plan=GOOD_PLAN, tasks="- [x] T001 test\n- [X] T002 code\n"
    )
    assert check_specs_dir(tmp_path) == []


@pytest.mark.parametrize("extra", ["research.md", "data-model.md", "quickstart.md", "notes.txt"])
def test_extra_file_is_rejected(tmp_path: Path, extra: str) -> None:
    (_make(tmp_path) / extra).write_text("x", encoding="utf-8")
    assert any(extra in p for p in check_specs_dir(tmp_path))


@pytest.mark.parametrize("sub", ["contracts", "checklists"])
def test_subfolder_is_rejected(tmp_path: Path, sub: str) -> None:
    (_make(tmp_path) / sub).mkdir()
    assert any(f"{sub}/" in p for p in check_specs_dir(tmp_path))


def test_missing_spec_md_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "002-ingestion").mkdir()
    assert any("spec.md is missing" in p for p in check_specs_dir(tmp_path))


@pytest.mark.parametrize("section", SPEC_SECTIONS)
def test_spec_missing_a_section_is_rejected(tmp_path: Path, section: str) -> None:
    spec = _make(tmp_path) / "spec.md"
    text = spec.read_text(encoding="utf-8")
    spec.write_text(re.sub(rf"(?m)^#+ {re.escape(section)}.*$", "", text), encoding="utf-8")
    assert any(f"'{section}'" in p for p in check_specs_dir(tmp_path))


@pytest.mark.parametrize("section", PLAN_SECTIONS)
def test_plan_missing_a_section_is_rejected(tmp_path: Path, section: str) -> None:
    _make(tmp_path, plan=GOOD_PLAN.replace(f"## {section}\n", ""))
    assert any(f"plan.md has no '{section}'" in p for p in check_specs_dir(tmp_path))


def test_in_progress_without_plan_and_tasks_is_rejected(tmp_path: Path) -> None:
    _make(tmp_path, status="In Progress")
    problems = check_specs_dir(tmp_path)
    assert any("plan.md is missing" in p for p in problems)
    assert any("tasks.md is missing" in p for p in problems)


def test_implemented_with_open_tasks_is_rejected(tmp_path: Path) -> None:
    _make(tmp_path, status="Implemented", plan=GOOD_PLAN, tasks="- [x] T001\n- [ ] T002\n")
    assert any("1 open" in p for p in check_specs_dir(tmp_path))


def test_unknown_status_is_rejected(tmp_path: Path) -> None:
    _make(tmp_path, status="Finished")
    assert any("Status must be one of" in p for p in check_specs_dir(tmp_path))


def test_backfill_spec_needs_no_plan_or_tasks(tmp_path: Path) -> None:
    _make(tmp_path, status="Implemented", extra="**Backfill**: yes\n")
    assert check_specs_dir(tmp_path) == []


@pytest.mark.parametrize("name", ["2-ingestion", "002_ingestion", "002-Ingestion", "ingestion"])
def test_bad_folder_name_is_rejected(tmp_path: Path, name: str) -> None:
    _make(tmp_path, name=name)
    assert any("folder name" in p for p in check_specs_dir(tmp_path))


def test_duplicate_number_is_rejected(tmp_path: Path) -> None:
    _make(tmp_path, name="002-ingestion")
    _make(tmp_path, name="002-sync")
    assert any("already used" in p for p in check_specs_dir(tmp_path))


def test_stray_file_in_specs_is_rejected(tmp_path: Path) -> None:
    _make(tmp_path)
    (tmp_path / "notes.md").write_text("x", encoding="utf-8")
    assert any("notes.md" in p for p in check_specs_dir(tmp_path))
