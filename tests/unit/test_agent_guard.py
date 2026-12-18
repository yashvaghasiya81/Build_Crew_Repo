"""The subagent guard hook (.claude/hooks/agent_guard.py).

Claude Code runs it before a subagent's tool call and blocks the call when it exits with 2.
`writes` mode keeps test-writer inside tests/; `bash` mode stops any subagent from committing,
pushing, rewriting git state, wiping the database or touching .env.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
GUARD = REPO_ROOT / ".claude" / "hooks" / "agent_guard.py"
BLOCKED = 2


def _run(mode: str, tool_input: dict[str, str]) -> subprocess.CompletedProcess[str]:
    payload = {"tool_name": "Write", "tool_input": tool_input, "cwd": str(REPO_ROOT)}
    return subprocess.run(
        [sys.executable, str(GUARD), mode],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
        env={"CLAUDE_PROJECT_DIR": str(REPO_ROOT), "SYSTEMROOT": "C:\\Windows"},
    )


@pytest.mark.parametrize(
    "path",
    [
        "tests/unit/ingestion/test_chunker.py",
        str(REPO_ROOT / "tests" / "security" / "test_ingestion_acl.py"),
        "tests/conftest.py",
    ],
)
def test_writes_inside_tests_are_allowed(path: str) -> None:
    assert _run("writes", {"file_path": path}).returncode == 0


@pytest.mark.parametrize(
    "path",
    [
        "src/rag/ingestion/service.py",
        "specs/002-ingestion/spec.md",
        ".claude/settings.json",
        ".env",
        "tests/../src/rag/shared/settings.py",
        str(REPO_ROOT.parent / "tests" / "outside_repo.py"),
        "",
    ],
)
def test_writes_outside_tests_are_blocked(path: str) -> None:
    result = _run("writes", {"file_path": path})
    assert result.returncode == BLOCKED
    assert "tests/" in result.stderr


@pytest.mark.parametrize(
    "command",
    [
        "uv run pytest tests/security -q",
        "uv run ruff check . && uv run mypy src",
        "git diff main...HEAD",
        "git log --oneline -5",
        "git status",
    ],
)
def test_safe_commands_are_allowed(command: str) -> None:
    assert _run("bash", {"command": command}).returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m 'x'",
        "git push origin HEAD",
        "uv run pytest && git push",
        "git reset --hard HEAD~1",
        "git checkout -- src/",
        "git stash",
        "docker compose down -v",
        "uv run alembic downgrade base",
        "cat .env",
        "type .env.example",
        "psql -c 'DROP TABLE chunks'",
        "rm -rf src",
    ],
)
def test_dangerous_commands_are_blocked(command: str) -> None:
    result = _run("bash", {"command": command})
    assert result.returncode == BLOCKED
    assert result.stderr


def test_unknown_mode_fails_closed() -> None:
    assert _run("nonsense", {"command": "git status"}).returncode == BLOCKED


# --- `spec` mode: spec-writer may write only specs/<NNN-name>/spec.md -------------------


@pytest.mark.parametrize(
    "path",
    [
        "specs/002-ingestion/spec.md",
        str(REPO_ROOT / "specs" / "003-document-route" / "spec.md"),
        ".specify/feature.json",
    ],
)
def test_spec_writer_may_write_spec_md(path: str) -> None:
    assert _run("spec", {"file_path": path}).returncode == 0


@pytest.mark.parametrize(
    "path",
    [
        "specs/002-ingestion/plan.md",
        "specs/002-ingestion/tasks.md",
        "specs/002-ingestion/research.md",
        "specs/002-ingestion/checklists/requirements.md",
        "specs/spec.md",
        "specs/ingestion/spec.md",
        "specs/002-ingestion/../../src/rag/x.py",
        "src/rag/ingestion/service.py",
        "tests/unit/test_x.py",
        ".specify/memory/constitution.md",
        "",
    ],
)
def test_spec_writer_may_not_write_anything_else(path: str) -> None:
    result = _run("spec", {"file_path": path})
    assert result.returncode == BLOCKED
    assert "spec.md" in result.stderr
