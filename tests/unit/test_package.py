import importlib

import pytest

MODULES = [
    "access",
    "api",
    "assistant",
    "cache",
    "generation",
    "guardrail",
    "ingestion",
    "retrieval",
    "routing",
    "shared",
    "sql",
]


@pytest.mark.parametrize("module", MODULES)
def test_module_is_importable(module: str) -> None:
    importlib.import_module(f"rag.{module}")
