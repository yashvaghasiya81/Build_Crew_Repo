import importlib

import pytest

# Modules that exist so far. Each spec's plan adds its module here when it creates it.
MODULES = [
    "access",
    "api",
    "shared",
]


@pytest.mark.parametrize("module", MODULES)
def test_module_is_importable(module: str) -> None:
    importlib.import_module(f"rag.{module}")
