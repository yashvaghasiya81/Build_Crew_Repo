"""Step timing and the audit of model replies, without changing production code.

`instrument(assistant)` swaps the step objects that `ChatAssistant` holds for timing proxies.
Every proxied call is timed; the durations of one question are collected by a `StepTimer`
and, when tracing is on, emitted as spans (see tracing.py). The proxies forward everything else
to the real object, so the pipeline behaves exactly as in production.
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from collections.abc import Callable
from typing import Any

from evals import tracing
from rag.assistant import ChatAssistant
from rag.retrieval import Retriever


class StepTimer:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._durations: dict[str, float] = {}
        self.parent: Any = None  # OpenTelemetry context of the question's root span, if tracing

    def begin(self) -> None:
        with self._lock:
            self._durations = {}

    def record(self, step: str, start: float, end: float, attrs: dict[str, Any]) -> None:
        with self._lock:
            self._durations[step] = self._durations.get(step, 0.0) + (end - start) * 1000
        tracing.emit(step, start, end, attrs, parent=self.parent)

    def end(self) -> dict[str, float]:
        with self._lock:
            return {k: round(v, 1) for k, v in self._durations.items()}


def _describe(step: str, args: tuple[Any, ...], result: Any) -> dict[str, Any]:
    """Span attributes. Text is included only when tracing is on (eval data is synthetic)."""
    attrs: dict[str, Any] = {"step": step}
    if args and isinstance(args[0], str) and tracing.enabled():
        attrs["question"] = args[0]
    if step == "intent" and result is not None:
        attrs.update(label=result.label, confidence=result.confidence)
    elif step == "retrieval" and isinstance(result, list):
        attrs.update(chunks=len(result))
        if tracing.enabled():
            attrs["chunk_text"] = "\n---\n".join(c.text for c in result)
    elif step == "sql" and result is not None:
        attrs.update(kind=result.kind, reject_reason=result.reject_reason or "")
        if tracing.enabled():
            attrs["sql_text"] = result.sql_text
    elif step == "answer" and result is not None and tracing.enabled():
        attrs["answer"] = getattr(result, "text", "") or ""
    elif step == "guardrail" and result is not None and hasattr(result, "allowed"):
        attrs.update(allowed=result.allowed)
    return attrs


class _Proxy:
    def __init__(self, target: Any, step: str, methods: tuple[str, ...], timer: StepTimer) -> None:
        self._target = target
        self._step = step
        self._timer = timer
        for name in methods:
            setattr(self, name, self._wrap(name))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._target, name)

    def _wrap(self, name: str) -> Callable[..., Any]:
        fn = getattr(self._target, name)

        def timed(*args: Any, **kwargs: Any) -> Any:
            start = time.perf_counter()
            result = fn(*args, **kwargs)
            self._timer.record(
                self._step, start, time.perf_counter(), _describe(self._step, args, result)
            )
            return result

        return timed


def wrap_cache(cache: Any, timer: StepTimer) -> Any:
    return _Proxy(cache, "cache", ("get", "put"), timer)


def instrument(assistant: ChatAssistant, timer: StepTimer) -> dict[str, Any]:
    """Wrap the assistant's steps. Returns the unwrapped objects the harness calls directly."""
    raw: dict[str, Any] = {
        "retriever": assistant._retriever,
        "cache": assistant._cache,
    }
    assistant._input_guard = _Proxy(assistant._input_guard, "guardrail", ("check_input",), timer)
    assistant._output_guard = _Proxy(assistant._output_guard, "guardrail", ("check_output",), timer)
    assistant._intent = _Proxy(assistant._intent, "intent", ("route",), timer)
    assistant._answerer = _Proxy(assistant._answerer, "answer", ("answer",), timer)
    if assistant._data_route is not None:
        assistant._data_route = _Proxy(assistant._data_route, "sql", ("run",), timer)
    retriever: Retriever = assistant._retriever
    if retriever._reranker is not None:
        retriever._reranker = _Proxy(retriever._reranker, "rerank", ("rerank",), timer)
    assistant._retriever = _Proxy(retriever, "retrieval", ("retrieve",), timer)
    return raw


class ModelEventCounter:
    """Counts `model_failed` and `model_unparseable` events from the model router's logger.

    The router logs only the error type, never prompts or replies (spec 003 FR-040)."""

    def __init__(self) -> None:
        self.counts: Counter[str] = Counter()

    def install(self) -> None:
        from rag.shared import llm

        if isinstance(llm._log, _CountingLog):
            return
        llm._log = _CountingLog(llm._log, self.counts)  # type: ignore[assignment]


class _CountingLog:
    def __init__(self, inner: Any, counts: Counter[str]) -> None:
        self._inner = inner
        self._counts = counts

    def warning(self, event: str, **kwargs: Any) -> Any:
        if event in ("model_failed", "model_unparseable"):
            self._counts[event] += 1
        return self._inner.warning(event, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)
