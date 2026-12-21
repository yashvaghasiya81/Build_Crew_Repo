"""Tracing for eval runs (spec 005 FR-017). Off unless `EVAL_TRACING=1`.

With the flag: OpenInference instrumentors for Google ADK and LiteLLM (prompts, models, latency)
plus the harness's step spans are exported over OTLP/HTTP to Phoenix. Step spans carry question,
answer and chunk text, which production logging forbids (003 FR-007); that is why this is eval-only
and why the flag must be set explicitly. Without the flag nothing is exported.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

DEFAULT_ENDPOINT = "http://localhost:6006/v1/traces"
_tracer: Any = None
_offset_ns = time.time_ns() - int(time.perf_counter() * 1e9)


def enabled() -> bool:
    return os.environ.get("EVAL_TRACING") == "1"


def endpoint() -> str:
    """The OTLP traces URL; the `/v1/traces` path is added when the setting omits it."""
    url = os.environ.get("PHOENIX_COLLECTOR_ENDPOINT", DEFAULT_ENDPOINT).rstrip("/")
    return url if url.endswith("/v1/traces") else f"{url}/v1/traces"


def setup() -> bool:
    """Start exporting spans to Phoenix when `EVAL_TRACING=1`. Returns whether tracing is on."""
    global _tracer
    if not enabled():
        return False
    from openinference.instrumentation.google_adk import GoogleADKInstrumentor
    from openinference.instrumentation.litellm import LiteLLMInstrumentor
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    project = os.environ.get("PHOENIX_PROJECT_NAME", "hackathon")
    provider = TracerProvider(
        resource=Resource.create({"service.name": "build-crew-evals", "openinference.project.name": project})
    )
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint(), headers=_auth_headers())))
    trace.set_tracer_provider(provider)
    GoogleADKInstrumentor().instrument(tracer_provider=provider)
    LiteLLMInstrumentor().instrument(tracer_provider=provider)
    _tracer = trace.get_tracer("build_crew.evals")
    return True


def _primitive(value: Any) -> Any:
    return value if isinstance(value, (str, int, float, bool)) else str(value)


def emit(
    name: str, start: float, end: float, attrs: dict[str, Any] | None = None, parent: Any = None
) -> None:
    """Record a finished step as a span. `start`/`end` are perf_counter() seconds."""
    if _tracer is None:
        return
    s_ns = int(start * 1e9) + _offset_ns
    e_ns = int(end * 1e9) + _offset_ns
    span = _tracer.start_span(
        name,
        context=parent,
        start_time=s_ns,
        attributes={k: _primitive(v) for k, v in (attrs or {}).items()},
    )
    span.end(end_time=e_ns)


@contextmanager
def question_span(name: str, attrs: dict[str, Any]) -> Iterator[tuple[Any, Any]]:
    """The root span of one question. Yields (span, context) for the step spans to hang from;
    both are None when tracing is off."""
    if _tracer is None:
        yield None, None
        return
    from opentelemetry import trace

    span = _tracer.start_span(
        name, attributes={k: _primitive(v) for k, v in attrs.items()}
    )
    ctx = trace.set_span_in_context(span)
    try:
        yield span, ctx
    finally:
        span.end()


def _auth_headers() -> dict[str, str]:
    """Phoenix requires the access key on OTLP requests when auth is on."""
    key = os.environ.get("PHOENIX_API_KEY", "")
    return {"authorization": f"Bearer {key}"} if key else {}
