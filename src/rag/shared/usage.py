"""Per-request token metering for the daily token budget (product brief: rate limit).

`metering()` opens a meter for one request; every model call made while it is open adds
the provider-reported token count to it. Model calls run in worker threads, so callers
hand the context over with `contextvars.copy_context().run` (see `AdkBackend.call` and
the `both` route in `assistant/service.py`). With no meter open, nothing is recorded.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar


class TokenMeter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.total = 0

    def add(self, tokens: int) -> None:
        if tokens > 0:
            with self._lock:
                self.total += tokens


_meter: ContextVar[TokenMeter | None] = ContextVar("token_meter", default=None)


@contextmanager
def metering() -> Iterator[TokenMeter]:
    meter = TokenMeter()
    reset = _meter.set(meter)
    try:
        yield meter
    finally:
        _meter.reset(reset)


def record_tokens(tokens: int) -> None:
    meter = _meter.get()
    if meter is not None:
        meter.add(tokens)
