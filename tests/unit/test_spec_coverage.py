"""Spec ↔ test traceability: the check that makes this project spec-*driven*.

Every requirement (FR-###) in `specs/<NNN-feature>/spec.md` is proved by at least one test tagged
`@pytest.mark.spec("<NNN>", "FR-###", ...)`. The rules:

- A tag must point to a spec folder and a requirement that exist (no stale or mistyped tags).
- Once a spec's status is `Implemented`, every **security** requirement (one whose test path is
  in `tests/security/`) must have a tagged test. Light testing mode (.claude/rules/testing.md):
  other requirements don't need one. Draft / In Progress specs are not enforced yet.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SPECS_DIR = REPO_ROOT / "specs"
TESTS_DIR = REPO_ROOT / "tests"

_REQ_DEFINITION = re.compile(r"^(?:\|\s*|-\s+\*\*)(FR-\d{3})\b(.*)$", re.MULTILINE)
SECURITY_TESTS = "tests/security/"
_STATUS = re.compile(r"^\*\*Status\*\*:\s*([A-Za-z]+(?: [A-Za-z]+)?)", re.MULTILINE)


def _specs() -> dict[str, tuple[str, set[str], set[str]]]:
    """Spec number → (status, all requirement ids, security requirement ids)."""
    found: dict[str, tuple[str, set[str], set[str]]] = {}
    for spec_md in sorted(SPECS_DIR.glob("*/spec.md")):
        number = spec_md.parent.name.split("-", 1)[0]
        text = spec_md.read_text(encoding="utf-8")
        status_match = _STATUS.search(text)
        status = status_match.group(1).strip() if status_match else "Draft"
        defs = _REQ_DEFINITION.findall(text)
        security = {fr for fr, rest in defs if SECURITY_TESTS in rest}
        found[number] = (status, {fr for fr, _ in defs}, security)
    return found


def _is_spec_marker(node: ast.expr) -> bool:
    # Matches `pytest.mark.spec(...)`.
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "spec"
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "mark"
    )


def _tags() -> list[tuple[str, str, str, list[str]]]:
    """(test location, test name, spec number, requirement ids) for every spec tag in tests/."""
    tags = []
    for path in sorted(TESTS_DIR.rglob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for deco in node.decorator_list:
                if not _is_spec_marker(deco):
                    continue
                assert isinstance(deco, ast.Call)
                args = [a.value for a in deco.args if isinstance(a, ast.Constant)]
                assert len(args) == len(deco.args) >= 2, (
                    f"{path.name}::{node.name}: use @pytest.mark.spec('NNN', 'FR-###', ...) "
                    "with plain string arguments"
                )
                location = f"{path.relative_to(REPO_ROOT).as_posix()}::{node.name}"
                tags.append((location, node.name, str(args[0]), [str(a) for a in args[1:]]))
    return tags


SPECS = _specs()
TAGS = _tags()
IMPLEMENTED = sorted(n for n, (status, _, _) in SPECS.items() if status.lower() == "implemented")


def test_every_spec_tag_points_to_a_real_requirement() -> None:
    problems = []
    for location, _, number, reqs in TAGS:
        if number not in SPECS:
            problems.append(f"{location}: spec {number!r} has no specs/{number}-*/spec.md")
            continue
        for req in reqs:
            if req not in SPECS[number][1]:
                problems.append(f"{location}: {req} is not defined in spec {number}")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("number", IMPLEMENTED)
def test_implemented_spec_has_a_test_for_every_security_requirement(number: str) -> None:
    covered: dict[str, list[str]] = defaultdict(list)
    for location, _, tag_number, reqs in TAGS:
        if tag_number == number:
            for req in reqs:
                covered[req].append(location)
    _, defined, required = SPECS[number]
    assert defined, f"spec {number} is Implemented but defines no FR-### requirements"
    missing = sorted(required - covered.keys())
    assert not missing, (
        f"spec {number} is Implemented but these security requirements have no "
        f"@pytest.mark.spec({number!r}, ...) test: {', '.join(missing)}"
    )
