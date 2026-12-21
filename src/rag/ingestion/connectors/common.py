"""Helpers shared by the cloud connectors (spec 008).

`request()` is the only place a provider is called. It retries 429 and 5xx responses with a
short back-off, and turns every failure into `SourceUnreachable` with no detail: a provider
error body can quote file names, emails or tokens, so it is never kept.
"""

import time
from typing import Any

import httpx

from rag.ingestion.base import FileKind, SourceUnreachable
from rag.ingestion.parse import DOCUMENT_SUFFIXES, suffix

TIMEOUT_SECONDS = 30.0
MAX_ATTEMPTS = 3
MAX_FOLDER_DEPTH = 20


def document_kind(name: str) -> FileKind:
    """Cloud files are documents or unsupported; tables (CSV) stay local (spec 008)."""
    return FileKind.DOCUMENT if suffix(name) in DOCUMENT_SUFFIXES else FileKind.UNSUPPORTED


def request(client: httpx.Client, method: str, url: str, **kwargs: Any) -> httpx.Response:
    """Send one request with retry on 429 and 5xx. Any final failure is `SourceUnreachable`."""
    for attempt in range(MAX_ATTEMPTS):
        last = attempt == MAX_ATTEMPTS - 1
        try:
            response = client.request(method, url, **kwargs)
        except httpx.HTTPError:
            if last:
                raise SourceUnreachable("source request failed") from None
            time.sleep(0.5 * (attempt + 1))
            continue
        if response.status_code == 429 or response.status_code >= 500:
            if last:
                raise SourceUnreachable("source unavailable")
            time.sleep(0.5 * (attempt + 1))
            continue
        if response.status_code >= 400:
            raise SourceUnreachable("source refused the request")
        return response
    raise SourceUnreachable(
        "source unavailable"
    )  # pragma: no cover - loop always returns or raises
