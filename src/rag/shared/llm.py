"""Model access for every LLM task (spec 003 FR-039 – FR-041; used by spec 004's SQL agent).

- `configs/models.yaml` maps each task (`intent`, `answer`, `sql`) to a primary and a
  fallback model; no model id is written in code.
- `ModelRouter.complete(task, instruction, user_content, schema)` calls the primary and,
  on an error, a timeout or empty output, makes the same call once with the fallback.
- `AdkBackend` runs each call as a one-shot Google ADK `LlmAgent` on a LiteLLM model, with
  a constant instruction, a JSON output schema and **no tools**: a model can only write
  text, never act, so injected text has nothing to take over (spec 003 FR-025).

Variable data (question, turns, retrieved text, rows) only ever goes in `user_content`,
never in the instruction (security invariant 5).
"""

import contextvars
import json
import os
import socket
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ValidationError

from rag.shared.logging import get_logger
from rag.shared.usage import record_tokens

_log = get_logger("rag.llm")

PLACEHOLDER_IDS = {"", "tbd", "todo", "changeme"}


class ModelConfigError(RuntimeError):
    """`configs/models.yaml` lacks a usable model id for a task (raised at startup)."""


class ModelUnavailable(RuntimeError):
    """Both the primary and the fallback model failed for one call."""


@dataclass(frozen=True)
class TaskModel:
    provider: str
    model: str
    data_class: str = "synthetic_only"

    @property
    def model_id(self) -> str:
        """The LiteLLM model id, `<provider>/<model>`."""
        return f"{self.provider}/{self.model}"


@dataclass(frozen=True)
class TaskRoute:
    primary: TaskModel
    fallback: TaskModel


@dataclass(frozen=True)
class ModelReply:
    text: str
    model: str  # the LiteLLM id of the model that answered


def _task_model(raw: Any) -> TaskModel:
    raw = raw or {}
    return TaskModel(
        provider=str(raw.get("provider") or ""),
        model=str(raw.get("model") or ""),
        data_class=str(raw.get("data_class") or "synthetic_only"),
    )


def load_model_routes(path: Path) -> dict[str, TaskRoute]:
    with path.open(encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f) or {}
    return {
        task: TaskRoute(_task_model(m.get("primary")), _task_model(m.get("fallback")))
        for task, m in config.items()
        if isinstance(m, Mapping)
    }


def check_model_ids(tasks: Sequence[str], path: Path) -> None:
    """Refuse to start if a task has no usable primary or fallback id (FR-041)."""
    routes = load_model_routes(path)
    missing = []
    for task in tasks:
        route = routes.get(task)
        if route is None:
            missing.append(task)
            continue
        for role, model in (("primary", route.primary), ("fallback", route.fallback)):
            if model.provider.lower() in PLACEHOLDER_IDS or model.model.lower() in PLACEHOLDER_IDS:
                missing.append(f"{task}.{role}")
    if missing:
        raise ModelConfigError("configs/models.yaml has no model id for: " + ", ".join(missing))


class LlmBackend(Protocol):
    """One raw call to one model; returns the model's text (JSON for a schema)."""

    def call(
        self,
        model_id: str,
        instruction: str,
        user_content: str,
        schema: type[BaseModel],
        timeout: float,
    ) -> str: ...


class ModelClient(Protocol):
    """What the intent, answer and SQL steps code against (fakes implement it in tests)."""

    def complete(
        self, task: str, instruction: str, user_content: str, schema: type[BaseModel]
    ) -> ModelReply: ...


def extract_json(text: str, schema: type[BaseModel]) -> str | None:
    """The JSON object in `text` that matches `schema`, as a JSON string, else None.

    Some models wrap the object in a code fence or write reasoning before it. The whole
    reply is tried first; then every top-level `{...}` object in it, the last one first
    (the answer comes after any reasoning).
    """
    candidates: list[str] = []
    decoder = json.JSONDecoder()
    i = text.find("{")
    while i != -1:
        try:
            obj, end = decoder.raw_decode(text, i)
        except ValueError:
            i = text.find("{", i + 1)
            continue
        if isinstance(obj, dict):
            candidates.append(json.dumps(obj))
        i = text.find("{", end)
    for candidate in [text.strip(), *reversed(candidates)]:
        try:
            schema.model_validate_json(candidate)
        except ValidationError:
            continue
        return candidate
    return None


# Provider errors that usually clear within seconds (e.g. Gemini "model overloaded"):
# the same model gets one more try after a short pause before the fallback is used.
TRANSIENT_ERRORS = frozenset(
    {"ServiceUnavailableError", "InternalServerError", "APIConnectionError"}
)
TRANSIENT_RETRY_DELAY_SECONDS = 1.5


class ModelRouter:
    """Primary, then the fallback once on error, timeout or empty output (FR-040).

    A transient provider error (overload, 5xx) gets one retry on the same model first.
    """

    def __init__(
        self,
        routes: Mapping[str, TaskRoute],
        backend: LlmBackend,
        timeouts: Mapping[str, float] | None = None,
        default_timeout: float = 8.0,
    ) -> None:
        self._routes = dict(routes)
        self._backend = backend
        self._timeouts = dict(timeouts or {})
        self._default_timeout = default_timeout

    def complete(
        self, task: str, instruction: str, user_content: str, schema: type[BaseModel]
    ) -> ModelReply:
        route = self._routes.get(task)
        if route is None:
            raise ModelUnavailable(f"no model route for task {task!r}")
        timeout = float(self._timeouts.get(task, self._default_timeout))
        unreadable: ModelReply | None = None
        for model in (route.primary, route.fallback):
            try:
                text = self._call(model.model_id, instruction, user_content, schema, timeout)
            except Exception as exc:  # noqa: BLE001 - any failure moves on to the fallback
                # The error type only: never the prompt, the reply or a key.
                _log.warning(
                    "model_failed", task=task, model=model.model_id, error=type(exc).__name__
                )
                continue
            if not text or not text.strip():
                continue
            json_text = extract_json(text, schema)
            if json_text is not None:
                return ModelReply(text=json_text, model=model.model_id)
            # No object matching the schema (e.g. reasoning text only): try the fallback,
            # but keep this reply so the caller's own "unreadable" handling still applies.
            _log.warning("model_unparseable", task=task, model=model.model_id)
            unreadable = unreadable or ModelReply(text=text.strip(), model=model.model_id)
        if unreadable is not None:
            return unreadable
        raise ModelUnavailable(f"both models failed for task {task!r}")

    def _call(
        self,
        model_id: str,
        instruction: str,
        user_content: str,
        schema: type[BaseModel],
        timeout: float,
    ) -> str:
        try:
            return self._backend.call(model_id, instruction, user_content, schema, timeout)
        except Exception as exc:
            if type(exc).__name__ not in TRANSIENT_ERRORS:
                raise
            _log.info("model_retry", model=model_id, error=type(exc).__name__)
            time.sleep(TRANSIENT_RETRY_DELAY_SECONDS)
            return self._backend.call(model_id, instruction, user_content, schema, timeout)


# Ollama may run on another PC that is off or has a new address. A dropped connection would
# otherwise use up each call's whole timeout before the fallback runs.
OLLAMA_PROVIDERS = ("ollama_chat/", "ollama/")
OLLAMA_CONNECT_SECONDS = 1.5
OLLAMA_DOWN_SECONDS = 30.0


class OllamaUnreachable(RuntimeError):
    """The Ollama server does not accept connections; not retried, the fallback runs at once."""


class OllamaProbe:
    """A quick connection check before each Ollama call; "down" is remembered for 30 seconds."""

    def __init__(self) -> None:
        self._down_until = 0.0

    def check(self) -> None:
        if time.monotonic() < self._down_until:
            raise OllamaUnreachable("Ollama was unreachable moments ago")
        url = urlsplit(os.environ.get("OLLAMA_API_BASE") or "http://localhost:11434")
        port = url.port or (443 if url.scheme == "https" else 80)
        try:
            socket.create_connection((url.hostname or "", port), OLLAMA_CONNECT_SECONDS).close()
        except OSError as exc:
            self._down_until = time.monotonic() + OLLAMA_DOWN_SECONDS
            raise OllamaUnreachable("Ollama is unreachable") from exc


class AdkBackend:
    """Runs each call as a one-shot ADK `LlmAgent` (no tools, no transfers, no memory).

    Agents are cached per (model, instruction, schema). Every call gets a fresh in-memory
    session, so nothing carries over between requests or users. The call runs in a worker
    thread so a slow model can be abandoned at `timeout` (the fallback then runs).
    """

    APP_NAME = "build_crew"

    def __init__(self, max_workers: int = 8) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="llm")
        self._runners: dict[tuple[str, str, str], Any] = {}
        self._lock = threading.Lock()
        self._ollama = OllamaProbe()

    def call(
        self,
        model_id: str,
        instruction: str,
        user_content: str,
        schema: type[BaseModel],
        timeout: float,
    ) -> str:
        if model_id.startswith(OLLAMA_PROVIDERS):
            self._ollama.check()
        # copy_context: the worker thread sees the request's token meter (rate limit).
        future = self._pool.submit(
            contextvars.copy_context().run, self._run, model_id, instruction, user_content, schema, timeout
        )
        try:
            return future.result(timeout=timeout)
        except FutureTimeout as exc:
            future.cancel()
            raise TimeoutError(f"{model_id} timed out after {timeout}s") from exc

    def _runner(
        self, model_id: str, instruction: str, schema: type[BaseModel], timeout: float
    ) -> Any:
        key = (model_id, instruction, schema.__qualname__)
        with self._lock:
            if key not in self._runners:
                # Imported here so modules that only need the Protocols don't load ADK.
                from google.adk.agents import LlmAgent
                from google.adk.models.lite_llm import LiteLlm
                from google.adk.runners import InMemoryRunner

                # Closing the request at the timeout makes Ollama stop generating, so an
                # abandoned call does not keep its CPU busy and slow down the next one.
                extra = {"timeout": timeout} if model_id.startswith(OLLAMA_PROVIDERS) else {}
                agent = LlmAgent(
                    name=f"{schema.__name__.lower()}_agent",
                    # No client-side retries: a rate-limited call (429) must fail at once so the
                    # fallback runs, instead of waiting inside the timeout (spec 003 FR-040).
                    model=LiteLlm(model=model_id, num_retries=0, **extra),
                    # A provider function, so ADK never templates `{...}` in the text.
                    instruction=_constant_instruction(instruction),
                    output_schema=schema,
                    tools=[],
                    include_contents="none",
                    disallow_transfer_to_parent=True,
                    disallow_transfer_to_peers=True,
                )
                self._runners[key] = InMemoryRunner(agent=agent, app_name=self.APP_NAME)
            return self._runners[key]

    def _run(
        self,
        model_id: str,
        instruction: str,
        user_content: str,
        schema: type[BaseModel],
        timeout: float,
    ) -> str:
        from google.genai import types

        runner = self._runner(model_id, instruction, schema, timeout)
        user_id, session_id = "request", uuid.uuid4().hex
        runner.session_service.create_session_sync(
            app_name=self.APP_NAME, user_id=user_id, session_id=session_id
        )
        message = types.Content(role="user", parts=[types.Part(text=user_content)])
        text = ""
        try:
            for event in runner.run(user_id=user_id, session_id=session_id, new_message=message):
                usage = getattr(event, "usage_metadata", None)
                if usage is not None and event.is_final_response():
                    record_tokens(int(getattr(usage, "total_token_count", 0) or 0))
                if event.is_final_response() and event.content and event.content.parts:
                    text = "".join(p.text or "" for p in event.content.parts)
        finally:
            runner.session_service.delete_session_sync(
                app_name=self.APP_NAME, user_id=user_id, session_id=session_id
            )
        return text


def _constant_instruction(text: str) -> Callable[[Any], str]:
    def provide(_ctx: Any) -> str:
        return text

    return provide


def load_timeouts(rag_config: Path) -> dict[str, float]:
    """Per-task timeouts from `configs/rag_config.yaml` `models.timeout_seconds`."""
    with rag_config.open(encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f) or {}
    raw = ((config.get("models") or {}).get("timeout_seconds")) or {}
    return {str(task): float(seconds) for task, seconds in raw.items()}
