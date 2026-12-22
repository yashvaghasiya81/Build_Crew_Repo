"""Module boundaries (CLAUDE.md module convention, spec 003 FR-038).

- The question-pipeline layers (retrieval, routing, generation, guardrail, cache, and
  sql from spec 004) never
  import each other; only `assistant/` combines them.
- `api/` imports only `assistant`, `access` and `shared`.
- Across modules, imports go through the package (`rag.retrieval`), never into its files
  (`rag.retrieval.pg_search`). `shared/` is the exception any module may reach into.
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "rag"
LAYERS = ("retrieval", "routing", "generation", "guardrail", "cache", "sql")
# `admin` (spec 017): the admin panel is not a question-pipeline layer; the API wires its routes.
API_ALLOWED = {"assistant", "access", "admin", "shared", "api"}


def _imports(module: str) -> list[tuple[Path, str]]:
    """(file, imported dotted name) for every `rag.*` import in src/rag/<module>/."""
    found = []
    for path in sorted((SRC / module).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            found += [(path, n) for n in names if n == "rag" or n.startswith("rag.")]
    return found


def _modules() -> list[str]:
    return sorted(p.name for p in SRC.iterdir() if (p / "__init__.py").is_file())


@pytest.mark.spec("003", "FR-038")
@pytest.mark.parametrize("layer", LAYERS)
def test_only_assistant_calls_across_layers(layer: str) -> None:
    bad = [
        f"{path.relative_to(SRC)} imports {name}"
        for path, name in _imports(layer)
        if name.split(".")[1:2] and name.split(".")[1] in LAYERS and name.split(".")[1] != layer
    ]
    assert not bad, "\n".join(bad)


@pytest.mark.spec("003", "FR-038")
def test_api_imports_only_assistant_access_and_shared() -> None:
    bad = [
        f"{path.relative_to(SRC)} imports {name}"
        for path, name in _imports("api")
        if name.split(".")[1:2] and name.split(".")[1] not in API_ALLOWED
    ]
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("module", _modules())
def test_other_modules_are_imported_through_their_package(module: str) -> None:
    bad = []
    for path, name in _imports(module):
        parts = name.split(".")
        if len(parts) > 2 and parts[1] not in (module, "shared"):
            bad.append(f"{path.relative_to(SRC)} imports {name}; use rag.{parts[1]}")
    assert not bad, "\n".join(bad)
