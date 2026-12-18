"""PreToolUse guard for Build_Crew subagents (wired in .claude/agents/*.md frontmatter).

Usage: python agent_guard.py writes   # Write/Edit: allow only files under <repo>/tests/
       python agent_guard.py spec     # Write/Edit: allow only specs/<NNN-name>/spec.md
       python agent_guard.py bash     # Bash: block git writes, DB wipes, .env, rm -rf

Reads the hook JSON from stdin. Exit 0 = allow; exit 2 = block (stderr is shown to the agent).
Anything unexpected (bad JSON, unknown mode) blocks: the guard fails closed.
Standard library only, so it runs without the project venv.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

BLOCK = 2

_DANGEROUS_BASH = [
    (r"\bgit\s+(commit|push|reset|checkout|switch|restore|merge|rebase|stash|clean|tag|branch\s+-[dD])\b",
     "subagents must not change git state; the main session commits when the user asks"),
    (r"\bdocker(-compose|\s+compose)?\s+(down|rm|volume\s+rm|system\s+prune)\b",
     "subagents must not stop or delete containers or volumes"),
    (r"\balembic\s+downgrade\b", "subagents must not downgrade the database"),
    (r"\b(drop|truncate)\s+(database|table|schema|role)\b", "subagents must not drop database objects"),
    (r"(^|[\s'\"/\\=<>|;&(])\.env(\.[\w.-]+)?\b", "subagents must not read or write .env files"),
    (r"\brm\s+-[a-zA-Z]*[rf]", "subagents must not delete files recursively"),
    (r"\b(Remove-Item|del|rmdir)\b", "subagents must not delete files"),
]


def _block(reason: str) -> int:
    print(f"Blocked by .claude/hooks/agent_guard.py: {reason}", file=sys.stderr)
    return BLOCK


def _repo_root(payload: dict[str, object]) -> Path:
    root = os.environ.get("CLAUDE_PROJECT_DIR") or str(payload.get("cwd") or "")
    return Path(root or Path(__file__).resolve().parents[2]).resolve()


def check_write(payload: dict[str, object]) -> int:
    tool_input = payload.get("tool_input")
    path = tool_input.get("file_path", "") if isinstance(tool_input, dict) else ""
    if not isinstance(path, str) or not path.strip():
        return _block("no file path given; test-writer may only write under tests/")
    root = _repo_root(payload)
    target = Path(path)
    target = (target if target.is_absolute() else root / target).resolve()
    tests_dir = (root / "tests").resolve()
    if target == tests_dir or tests_dir in target.parents:
        return 0
    return _block(f"{path} is outside tests/; test-writer may only write under tests/")


_SPEC_FILE = re.compile(r"^specs/\d{3}-[a-z0-9]+(?:-[a-z0-9]+)*/spec\.md$")
_SPEC_STATE = ".specify/feature.json"  # Spec Kit's local "current feature" pointer (gitignored)


def check_spec_write(payload: dict[str, object]) -> int:
    tool_input = payload.get("tool_input")
    path = tool_input.get("file_path", "") if isinstance(tool_input, dict) else ""
    reason = "spec-writer may only write specs/<NNN-name>/spec.md"
    if not isinstance(path, str) or not path.strip():
        return _block(f"no file path given; {reason}")
    root = _repo_root(payload)
    target = Path(path)
    target = (target if target.is_absolute() else root / target).resolve()
    try:
        relative = target.relative_to(root).as_posix()
    except ValueError:
        return _block(f"{path} is outside the repo; {reason}")
    if _SPEC_FILE.match(relative) or relative == _SPEC_STATE:
        return 0
    return _block(f"{path} is not allowed; {reason} (3-file rule: no checklists or extra files)")


def check_bash(payload: dict[str, object]) -> int:
    tool_input = payload.get("tool_input")
    command = tool_input.get("command", "") if isinstance(tool_input, dict) else ""
    if not isinstance(command, str):
        return _block("no command given")
    for pattern, reason in _DANGEROUS_BASH:
        if re.search(pattern, command, re.IGNORECASE):
            return _block(reason)
    return 0


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return _block("could not parse hook input")
    if not isinstance(payload, dict):
        return _block("unexpected hook input")
    if mode == "writes":
        return check_write(payload)
    if mode == "spec":
        return check_spec_write(payload)
    if mode == "bash":
        return check_bash(payload)
    return _block(f"unknown guard mode {mode!r}")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
