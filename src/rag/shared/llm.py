"""Model access for every LLM task (spec 003 FR-039 – FR-041; used by spec 004's SQL agent).

- `configs/models.yaml` maps each task (`intent`, `answer`, `sql`) to an ordered list of models
  (primary, fallback, then any further ones); no model id is written in code.
- `ModelRouter.complete(task, instruction, user_content, schema)` is the model gateway (spec
  021): it picks a model with room left and moves on when one fails or is at its limit.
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
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ValidationError

from rag.shared.logging import get_logger
from rag.shared.model_limits import LimitBook
from rag.shared.usage import record_tokens

_log = get_logger("rag.llm")

PLACEHOLDER_IDS = {"", "tbd", "todo", "changeme"}


class ModelConfigError(RuntimeError):
    """`configs/models.yaml` lacks a usable model id for a task (raised at startup)."""


class ModelUnavailable(RuntimeError):
    """No model could answer one call."""


class ModelBusy(ModelUnavailable):
    """Every model for the task is at its limit, and none frees up in time (spec 021 FR-006)."""


@dataclass(frozen=True)
class TaskModel:
    provider: str
    model: str
    data_class: str = "synthetic_only"
    tier: int = 0  # lower is tried first; models of one tier share the load
    heavy_from_chars: int | None = None  # tried first for inputs at least this long
    timeout: float | None = None  # overrides the task's timeout

    def tier_for(self, chars: int) -> int:
        heavy = self.heavy_from_chars is not None and chars >= self.heavy_from_chars
        return -1 if heavy else self.tier

    @property
    def model_id(self) -> str:
        """The LiteLLM model id, `<provider>/<model>`."""
        return f"{self.provider}/{self.model}"


@dataclass(frozen=True)
class TaskRoute:
    primary: TaskModel
    fallback: TaskModel
    more: tuple[TaskModel, ...] = ()

    @property
    def models(self) -> tuple[TaskModel, ...]:
        return (self.primary, self.fallback, *self.more)


@dataclass(frozen=True)
class ModelReply:
    text: str
    model: str  # the LiteLLM id of the model that answered


def _task_model(raw: Any, tier: int = 0) -> TaskModel:
    raw = raw or {}
    return TaskModel(
        provider=str(raw.get("provider") or ""),
        model=str(raw.get("model") or ""),
        data_class=str(raw.get("data_class") or "synthetic_only"),
        tier=tier,
        heavy_from_chars=raw.get("heavy_from_chars"),
        timeout=raw.get("timeout"),
    )


def _task_route(mapping: Mapping[str, Any]) -> TaskRoute:
    """`primary`, `fallback`, then any other key in file order (`third`, `fourth`, ...)."""
    names = ["primary", "fallback", *(k for k in mapping if k not in ("primary", "fallback"))]
    models: list[TaskModel] = []
    tier = 0
    for name in names:
        raw = mapping.get(name) or {}
        if models and not raw.get("share"):
            tier += 1
        models.append(_task_model(raw, tier))
    return TaskRoute(models[0], models[1], tuple(models[2:]))


def load_model_routes(path: Path) -> dict[str, TaskRoute]:
    with path.open(encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f) or {}
    return {
        task: _task_route(m)
        for task, m in config.items()
        if isinstance(m, Mapping)
    }


def check_model_ids(tasks: Sequence[str], path: Path) -> None:
    """Refuse to start if a task lacks a usable model id (FR-041)."""
    routes = load_model_routes(path)
    missing = []
    for task in tasks:
        route = routes.get(task)
        if route is None:
            missing.append(task)
            continue
        roles = ("primary", "fallback", *(f"model {n + 3}" for n in range(len(route.more))))
        for role, model in zip(roles, route.models, strict=True):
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


# Which environment variable a provider needs; without it the model is skipped (spec 021 FR-002).
PROVIDER_ENV = {
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "nvidia_nim": "NVIDIA_NIM_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "ollama": "OLLAMA_API_BASE",
    "ollama_chat": "OLLAMA_API_BASE",
}
# A wrong key or a retired model name does not fix itself within a minute.
SETUP_ERRORS = frozenset({"AuthenticationError", "PermissionDeniedError", "NotFoundError"})
SETUP_STATUS = frozenset({401, 402, 403, 404, 410})
SETUP_REST_SECONDS = 600.0
# NVIDIA's models think before replying unless told not to: 7 to 15 s instead of about 1 s.
NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False}}
SECOND_ROUND_PAUSE_SECONDS = 1.5
_CHARS_PER_TOKEN = 3.5
_REPLY_TOKENS = 600  # allowed for the reply when estimating a call's size

_deadline: ContextVar[float | None] = ContextVar("model_deadline", default=None)


@contextmanager
def model_time_budget(seconds: float) -> Iterator[None]:
    """All model calls and waits made inside share this much time (spec 021 FR-005)."""
    reset = _deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(reset)


def is_configured(model: TaskModel) -> bool:
    env = PROVIDER_ENV.get(model.provider)
    return env is None or bool(os.environ.get(env, "").strip())


def is_busy(exc: BaseException | None) -> bool:
    """True if `ModelBusy` is anywhere in the exception's causes."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, ModelBusy):
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False


class ModelRouter:
    """The model gateway (spec 021): every model call goes through `complete`.

    It tries a task's models in order, skipping one that has no key, is at its limit or is
    resting; models of the same tier share the load. When all are at their limit the call
    waits for the first free slot, within the question's time budget.
    """

    def __init__(
        self,
        routes: Mapping[str, TaskRoute],
        backend: LlmBackend,
        timeouts: Mapping[str, float] | None = None,
        default_timeout: float = 8.0,
        limits: LimitBook | None = None,
        question_seconds: float = 100.0,
    ) -> None:
        self._routes = dict(routes)
        self._backend = backend
        self._timeouts = dict(timeouts or {})
        self._default_timeout = default_timeout
        self._limits = limits or LimitBook()
        self._question_seconds = question_seconds
        self._waiting = 0
        self._waiting_lock = threading.Lock()

    def complete(
        self, task: str, instruction: str, user_content: str, schema: type[BaseModel]
    ) -> ModelReply:
        route = self._routes.get(task)
        if route is None:
            raise ModelUnavailable(f"no model route for task {task!r}")
        with _span(task) as note:
            return self._complete(task, route, instruction, user_content, schema, note)

    def _complete(
        self,
        task: str,
        route: TaskRoute,
        instruction: str,
        user_content: str,
        schema: type[BaseModel],
        note: Callable[..., None],
    ) -> ModelReply:
        started = time.monotonic()
        deadline = _deadline.get() or started + self._question_seconds
        tokens = int((len(instruction) + len(user_content)) / _CHARS_PER_TOKEN) + _REPLY_TOKENS
        models = [m for m in route.models if is_configured(m)]
        tiers = {m.model_id: m.tier_for(len(user_content)) for m in models}
        by_id = {m.model_id: m for m in models}
        left = set(by_id)
        second_round = False
        unreadable: ModelReply | None = None
        waited, attempts, busy = 0.0, 0, False

        while True:
            remaining = deadline - time.monotonic()
            candidates = [(tiers[m.model_id], m.model_id) for m in models if m.model_id in left]
            if remaining <= 0.5:
                break
            if not candidates:
                # Every model failed (not "limit reached"): one more round, then give up.
                if second_round or unreadable is not None or not by_id:
                    break
                second_round, left = True, set(by_id)
                time.sleep(min(SECOND_ROUND_PAUSE_SECONDS, remaining))
                continue
            model_id, wait = self._limits.acquire(candidates, tokens)
            if model_id is None:
                busy = True
                if wait >= remaining:
                    break  # nobody frees up in time: say so now rather than after the wait
                pause = min(wait, 0.5)
                self._pause(pause)
                waited += pause
                continue
            attempts += 1
            limit = by_id[model_id].timeout or self._timeouts.get(task, self._default_timeout)
            try:
                text = self._backend.call(
                    model_id, instruction, user_content, schema, min(float(limit), remaining)
                )
            except Exception as exc:  # noqa: BLE001 - any failure moves on to the next model
                self._note_failure(task, model_id, exc, left)
                continue
            json_text = extract_json(text, schema) if text and text.strip() else None
            if json_text is not None:
                self._limits.succeeded(model_id)
                note(model=model_id, waited=waited, attempts=attempts, outcome="answered")
                return ModelReply(text=json_text, model=model_id)
            # No object matching the schema (e.g. reasoning text only): try the next model, but
            # keep this reply so the caller's own "unreadable" handling still applies.
            _log.warning("model_unparseable", task=task, model=model_id)
            left.discard(model_id)
            if text and text.strip():
                unreadable = unreadable or ModelReply(text=text.strip(), model=model_id)

        if unreadable is not None:
            note(model=unreadable.model, waited=waited, attempts=attempts, outcome="unreadable")
            return unreadable
        note(model="", waited=waited, attempts=attempts, outcome="busy" if busy else "failed")
        if busy:
            raise ModelBusy(f"every model for task {task!r} is at its limit")
        raise ModelUnavailable(f"no model could answer for task {task!r}")

    def _note_failure(self, task: str, model_id: str, exc: Exception, left: set[str]) -> None:
        kind = type(exc).__name__
        # The error type only: never the prompt, the reply or a key.
        _log.warning("model_failed", task=task, model=model_id, error=kind)
        if kind == "RateLimitError":
            self._limits.limited(model_id, str(exc))  # stays a candidate: it may free up
            return
        left.discard(model_id)
        # Mistral's "You need a subscription" arrives as a plain APIError.
        no_plan = "need a subscription" in str(exc)
        if kind in SETUP_ERRORS or getattr(exc, "status_code", None) in SETUP_STATUS or no_plan:
            self._limits.rest(model_id, SETUP_REST_SECONDS, "check key, plan or model name")
        else:
            self._limits.failed(model_id)

    def _pause(self, seconds: float) -> None:
        with self._waiting_lock:
            self._waiting += 1
        try:
            time.sleep(seconds)
        finally:
            with self._waiting_lock:
                self._waiting -= 1

    def status(self) -> dict[str, Any]:
        """Counts for the operator's status page: no question, answer, user or key."""
        models = {m.model_id: m for r in self._routes.values() for m in r.models}
        used = [m.model_id for m in models.values() if is_configured(m)]
        return {
            "waiting": self._waiting,
            "tasks": {
                task: [
                    {"model": m.model_id, "ready": is_configured(m)} for m in route.models
                ]
                for task, route in self._routes.items()
            },
            "limits": self._limits.snapshot(used),
        }


@contextmanager
def _span(task: str) -> Iterator[Callable[..., None]]:
    """One trace span and one log line per gateway decision (spec 021 FR-007); no content."""
    try:
        from opentelemetry import trace
    except ImportError:
        yield lambda **values: _log.info("model_gateway", task=task, **values)
        return
    with trace.get_tracer("rag.model_gateway").start_as_current_span(
        f"model_gateway {task}", record_exception=False, set_status_on_exception=False
    ) as span:
        span.set_attribute("openinference.span.kind", "CHAIN")

        def note(**values: Any) -> None:
            values["waited"] = round(float(values["waited"]), 1)
            for name, value in values.items():
                span.set_attribute(f"gateway.{name}", value)
            _log.info("model_gateway", task=task, **values)

        yield note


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

    def __init__(self, max_workers: int = 40) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="llm")
        self._runners: dict[tuple[str, str, str], Any] = {}
        self._lock = threading.Lock()
        self._ollama = OllamaProbe()

    def warm(self) -> None:
        """Import the model client now: it takes seconds, which the first call would pay for."""
        import google.adk.agents
        import google.adk.models.lite_llm
        import google.adk.runners  # noqa: F401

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
                extra: dict[str, Any] = {}
                if model_id.startswith(OLLAMA_PROVIDERS):
                    extra["timeout"] = timeout
                elif model_id.startswith("nvidia_nim/"):
                    extra["extra_body"] = NO_THINKING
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
