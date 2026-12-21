"""Phoenix dashboard export (spec 005 FR-031): the golden set as a dataset, one experiment per run.

Uses `arize-phoenix-client` (`Client.datasets` and `Client.experiments`). If Phoenix is not
reachable, every function logs `phoenix_skipped` and returns None, so a run never fails on the
dashboard.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from rag.shared import get_logger

_log = get_logger("evals.phoenix")
DEFAULT_BASE_URL = "http://localhost:6006"
DATASET_NAME = "build-crew-golden"


def _client() -> Any:
    from phoenix.client import Client

    base = os.environ.get("PHOENIX_BASE_URL", DEFAULT_BASE_URL)
    client = Client(base_url=base)
    client.datasets.list(limit=1, timeout=3)  # cheap reachability check
    return client


def connect() -> Any | None:
    try:
        return _client()
    except Exception as exc:  # noqa: BLE001 - any failure means the dashboard is skipped
        _log.warning("phoenix_skipped", error=type(exc).__name__)
        return None


def upload_dataset(client: Any, items: list[Mapping[str, Any]]) -> Any | None:
    """Create the golden dataset, or add a new version when it exists (by name).

    Each example: input = question, user, id; output = reference answer; metadata = tags."""
    examples = [
        {
            "input": {"id": i["id"], "user": i["user"], "question": i["question"]},
            "output": {"reference_answer": i.get("reference_answer", "")},
            "metadata": {"tags": i.get("tags", []), "expected_route": i.get("expected_route", "")},
        }
        for i in items
    ]
    try:
        return client.datasets.create_dataset(
            name=DATASET_NAME,
            examples=examples,
            input_keys=["id", "user", "question"],
            output_keys=["reference_answer"],
            metadata_keys=["tags", "expected_route"],
            dataset_description="Golden set of the Build_Crew RAG evals (synthetic data).",
        )
    except Exception as exc:  # noqa: BLE001
        _log.warning("phoenix_dataset_failed", error=type(exc).__name__)
        return None


def create_experiment(client: Any, dataset: Any, run_id: str, metadata: Mapping[str, Any]) -> Any:
    return client.experiments.create(
        dataset_id=dataset.id,
        experiment_name=f"run-{run_id}",
        experiment_metadata=dict(metadata),
    )


def log_item(
    client: Any,
    experiment: Any,
    example_id: str,
    output: Mapping[str, Any],
    started: datetime,
    scores: Mapping[str, float | None],
    trace_id: str | None = None,
) -> None:
    run = client.experiments.log_run(
        experiment_id=experiment.id,
        dataset_example_id=example_id,
        output=dict(output),
        start_time=started,
        end_time=datetime.now(UTC),
        trace_id=trace_id,
    )
    for name, value in scores.items():
        if value is None:
            continue
        client.experiments.log_evaluation(
            experiment_run_id=run.id,
            name=name,
            annotator_kind="CODE",
            score=float(value),
        )


def example_ids(client: Any, dataset: Any) -> dict[str, str]:
    """Map golden item id -> Phoenix example id, from the stored dataset."""
    fetched = client.datasets.get_dataset(dataset=dataset)
    out: dict[str, str] = {}
    for example in getattr(fetched, "examples", []) or []:
        inputs = getattr(example, "input", None) or {}
        if isinstance(inputs, dict) and "id" in inputs:
            out[str(inputs["id"])] = str(example.id)
    return out
