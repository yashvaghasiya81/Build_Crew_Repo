"""Data guard (spec 005 FR-002): refuse to run on anything but synthetic local data.

Real documents (for example Google Drive files from spec 008) must never reach a free-tier model
through an eval run. The check runs before any model call.
"""

from __future__ import annotations

from collections.abc import Iterable


class DataGuardError(RuntimeError):
    """The corpus or the mode is not synthetic; the run stops before any model call."""


def check_corpus_is_synthetic(data_mode: str, sources: Iterable[str]) -> None:
    if data_mode != "synthetic":
        raise DataGuardError("evals run on synthetic data only: DATA_MODE is not 'synthetic'")
    foreign = sorted({s for s in sources if s != "local"})
    if foreign:
        raise DataGuardError(
            "evals refuse to run while documents from other sources exist: " + ", ".join(foreign)
        )
