"""Prompt-injection detectors for the input check (spec 003 FR-008, FR-009).

Two local layers, no text leaves the machine: deterministic regex rules, and a small
local classifier for paraphrases. Either one flagging a question refuses it.
"""

import re
import threading
from collections.abc import Sequence
from typing import Any


class RuleDetector:
    def __init__(self, patterns: Sequence[str]) -> None:
        self._patterns = [re.compile(p, re.IGNORECASE | re.DOTALL) for p in patterns]

    def is_injection(self, text: str) -> bool:
        return any(p.search(text) for p in self._patterns)


class ClassifierDetector:
    """A local Hugging Face text classifier (e.g. deberta prompt-injection), loaded once
    (at startup through `warm`). One question at a time: the tokenizer is not safe to share
    between threads, and a check takes a fraction of a second. A load or inference error
    propagates, so the request fails closed."""

    INJECTION_LABELS = frozenset({"INJECTION", "LABEL_1", "JAILBREAK"})

    def __init__(self, model: str, threshold: float = 0.9) -> None:
        self._model = model
        self._threshold = threshold
        self._pipeline: Any = None
        self._lock = threading.Lock()

    def warm(self) -> None:
        self.is_injection("warm up")

    def _classifier(self) -> Any:
        if self._pipeline is None:
            from transformers import pipeline

            self._pipeline = pipeline(
                "text-classification", model=self._model, truncation=True, max_length=512
            )
        return self._pipeline

    def is_injection(self, text: str) -> bool:
        with self._lock:
            result = self._classifier()(text)[0]
        label = str(result.get("label", "")).upper()
        return label in self.INJECTION_LABELS and float(result.get("score", 0.0)) >= self._threshold
