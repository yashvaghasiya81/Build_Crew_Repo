"""Data policy: every model must declare which data it may receive.

The app refuses to start with DATA_MODE=real if any task maps to a synthetic_only
model, so a missing or misspelled data_class would silently weaken that check.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml

MODELS_YAML = Path(__file__).resolve().parents[2] / "configs" / "models.yaml"
ALLOWED_DATA_CLASSES = {"synthetic_only", "internal"}


def _load() -> dict[str, Any]:
    with MODELS_YAML.open(encoding="utf-8") as f:
        data: dict[str, Any] = yaml.safe_load(f)
    return data


@pytest.mark.spec("001", "FR-004")
def test_every_task_has_primary_and_fallback() -> None:
    for task, mapping in _load().items():
        assert {"primary", "fallback"} <= set(mapping), f"{task} needs primary and fallback"


@pytest.mark.spec("001", "FR-004")
def test_every_model_declares_a_valid_data_class() -> None:
    for task, mapping in _load().items():
        for role in ("primary", "fallback"):
            data_class = mapping[role].get("data_class")
            assert data_class in ALLOWED_DATA_CLASSES, (
                f"{task}.{role} has data_class={data_class!r}; "
                f"must be one of {sorted(ALLOWED_DATA_CLASSES)}"
            )
