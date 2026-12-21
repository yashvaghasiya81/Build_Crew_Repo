"""Startup guard: real data must never reach a model marked synthetic_only."""

from pathlib import Path
from typing import Any

import yaml

from rag.shared.settings import DataMode

SAFE_FOR_REAL_DATA = "internal"


class DataPolicyError(RuntimeError):
    """Raised at startup when the model mapping breaks the data policy."""


def enforce_channel_policy(data_mode: DataMode, channel: str) -> None:
    """Refuse to start an external channel when DATA_MODE=real (spec 006 FR-013).

    Model labels do not cover this: an external channel such as Telegram sees every reply
    itself, so any real data would leave the company. Fails closed for every channel.
    """
    if data_mode == "real":
        raise DataPolicyError(
            f"DATA_MODE=real: the {channel} channel is synthetic-data only and will not start"
        )


def enforce_data_policy(data_mode: DataMode, models_config: Path) -> None:
    """Refuse to start if DATA_MODE=real and any task maps to a non-internal model.

    A model with no data_class counts as unsafe, so a missing field fails closed.
    """
    if data_mode != "real":
        return

    with models_config.open(encoding="utf-8") as f:
        tasks: dict[str, Any] = yaml.safe_load(f) or {}

    unsafe = [
        f"{task}.{role}"
        for task, mapping in tasks.items()
        for role, model in (mapping or {}).items()
        if (model or {}).get("data_class") != SAFE_FOR_REAL_DATA
    ]
    if unsafe:
        raise DataPolicyError(
            "DATA_MODE=real but these models are not marked data_class: internal: "
            + ", ".join(unsafe)
        )
