"""Optional tracing of the live app to Phoenix (OpenTelemetry + OpenInference).

Off by default. Set `APP_TRACING=1` to send one trace per chat request (intent, retrieval,
answer, guardrail, model calls) to the Phoenix collector. Content is hidden by default:
question text, retrieved document text and answers are not sent, only timings, routes,
models and counts. Set `APP_TRACING_CONTENT=1` only for a local debugging session.

Traces go to the project named by `PHOENIX_PROJECT_NAME` (default `hackathon`). The access key
is `PHOENIX_API_KEY` and the collector is `PHOENIX_COLLECTOR_ENDPOINT` (`/v1/traces` is added
when missing). If any part is missing or fails, the app logs a warning and runs without tracing.
"""

from __future__ import annotations

import os

from rag.shared import get_logger

_log = get_logger("shared.app_tracing")
DEFAULT_ENDPOINT = "http://localhost:6006/v1/traces"
DEFAULT_PROJECT = "hackathon"


def enabled() -> bool:
    return os.environ.get("APP_TRACING") == "1"


def _endpoint() -> str:
    url = os.environ.get("PHOENIX_COLLECTOR_ENDPOINT", DEFAULT_ENDPOINT).rstrip("/")
    return url if url.endswith("/v1/traces") else f"{url}/v1/traces"


def setup() -> bool:
    """Start exporting spans when `APP_TRACING=1`. Returns whether tracing is on."""
    if not enabled():
        return False
    if os.environ.get("APP_TRACING_CONTENT") != "1":
        # OpenInference reads these when the instrumentors start.
        os.environ.setdefault("OPENINFERENCE_HIDE_INPUTS", "true")
        os.environ.setdefault("OPENINFERENCE_HIDE_OUTPUTS", "true")
    try:
        from openinference.instrumentation.google_adk import GoogleADKInstrumentor
        from openinference.instrumentation.litellm import LiteLLMInstrumentor
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        key = os.environ.get("PHOENIX_API_KEY", "")
        provider = TracerProvider(
            resource=Resource.create(
                {
                    "service.name": "build-crew-api",
                    "openinference.project.name": os.environ.get(
                        "PHOENIX_PROJECT_NAME", DEFAULT_PROJECT
                    ),
                }
            )
        )
        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(
                    endpoint=_endpoint(),
                    headers={"authorization": f"Bearer {key}"} if key else {},
                )
            )
        )
        trace.set_tracer_provider(provider)
        GoogleADKInstrumentor().instrument(tracer_provider=provider)
        LiteLLMInstrumentor().instrument(tracer_provider=provider)
    except Exception as exc:  # noqa: BLE001 - tracing must never stop the app
        _log.warning("app_tracing_unavailable", error=type(exc).__name__)
        return False
    _log.info("app_tracing_on", project=os.environ.get("PHOENIX_PROJECT_NAME", DEFAULT_PROJECT))
    return True
