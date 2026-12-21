"""Google Drive source (spec 008, US1): My Drive folders and shared drives, read-only.

Auth: a service account whose key file lives outside the repository; the client shares the
folder with that account as reader. Only `drive.readonly` is requested (FR-021).

Access: each file's `permissions` list. A `user` grant needs an email; a `group` grant is
matched by display name; `anyone` and `domain` grants make the file unresolvable, so it is
skipped rather than shared with everyone (FR-009). The service account's own grant on the
folder is dropped, or every file would fail as an unknown person.
"""

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from google.auth.transport import Request as AuthRequest
from google.oauth2 import service_account

from rag.ingestion.base import FileKind, SkipReason, SourceAcl, SourceFile, SourceUnreachable
from rag.ingestion.connectors.common import (
    MAX_FOLDER_DEPTH,
    TIMEOUT_SECONDS,
    document_kind,
    request,
)

DRIVE = "https://www.googleapis.com/drive/v3"
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
NATIVE_PREFIX = "application/vnd.google-apps."
_ID = re.compile(r"^[A-Za-z0-9_-]{10,128}$")


class _Response:
    def __init__(self, response: httpx.Response) -> None:
        self.status = response.status_code
        self.headers = dict(response.headers)
        self.data = response.content


class _HttpxAuthRequest(AuthRequest):
    """Lets google-auth fetch tokens over the same httpx client, so no second HTTP stack."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def __call__(
        self,
        url: str,
        method: str = "GET",
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> _Response:
        return _Response(
            self._client.request(method, url, content=body, headers=headers, timeout=timeout)
        )


class GDriveConnector:
    source = "gdrive"

    def __init__(self, folder_id: str, service_account_file: Path | None) -> None:
        if not _ID.match(folder_id):
            raise ValueError("gdrive folder_id is not a Drive id")
        if service_account_file is None:
            raise ValueError("GDRIVE_SERVICE_ACCOUNT_FILE is not set")
        self.folder_id = folder_id
        self._key_file = service_account_file
        self._client = httpx.Client(timeout=TIMEOUT_SECONDS)
        self._token: str | None = None
        self._own_email = ""

    # -- session ----------------------------------------------------------------------

    def load(self) -> None:
        """Read the key and fetch a read-only token. Any failure is `SourceUnreachable`."""
        try:
            info = json.loads(self._key_file.read_text(encoding="utf-8"))
            creds = service_account.Credentials.from_service_account_info(  # type: ignore[no-untyped-call]
                info, scopes=SCOPES
            )
            creds.refresh(_HttpxAuthRequest(self._client))
            token = creds.token
            own = str(info.get("client_email", "")).lower()
        except Exception:  # noqa: BLE001 - key or token errors may quote secrets: never kept
            raise SourceUnreachable("authentication failed") from None
        if not token:
            raise SourceUnreachable("authentication failed")
        self._token = token
        self._own_email = own

    def _headers(self) -> dict[str, str]:
        if self._token is None:
            raise SourceUnreachable("source not loaded")
        return {"Authorization": f"Bearer {self._token}"}

    def _json(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        response = request(
            self._client, "GET", f"{DRIVE}{path}", params=params, headers=self._headers()
        )
        data = response.json()
        if not isinstance(data, dict):
            raise SourceUnreachable("unexpected source response")
        return data

    # -- files ------------------------------------------------------------------------

    def list_files(self) -> list[SourceFile]:
        files: list[SourceFile] = []
        self._walk(self.folder_id, files, depth=0)
        return sorted(files, key=lambda f: f.path)

    def _walk(self, folder: str, out: list[SourceFile], depth: int) -> None:
        if depth > MAX_FOLDER_DEPTH:
            return
        page: str | None = None
        while True:
            params = {
                "q": f"'{folder}' in parents and trashed = false",
                "fields": "nextPageToken,files(id,name,mimeType)",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
                "pageSize": "1000",
            }
            if page:
                params["pageToken"] = page
            data = self._json("/files", params)
            for item in data.get("files", []):
                file_id, name, mime = item["id"], item["name"], item.get("mimeType", "")
                if mime == FOLDER_MIME:
                    self._walk(file_id, out, depth + 1)
                elif mime == SHORTCUT_MIME or mime.startswith(NATIVE_PREFIX):
                    # Shortcuts are not followed (FR-007); native Docs/Sheets/Slides are not
                    # exported in this spec, so they are reported as unsupported.
                    out.append(SourceFile(file_id, FileKind.UNSUPPORTED, title=name))
                else:
                    out.append(SourceFile(file_id, document_kind(name), title=name))
            page = data.get("nextPageToken")
            if not page:
                return

    def read_bytes(self, file: SourceFile) -> bytes:
        response = request(
            self._client,
            "GET",
            f"{DRIVE}/files/{quote(file.path, safe='')}",
            params={"alt": "media", "supportsAllDrives": "true"},
            headers=self._headers(),
        )
        return response.content

    # -- access -----------------------------------------------------------------------

    def read_acl(self, file: SourceFile) -> SourceAcl:
        emails: set[str] = set()
        groups: set[str] = set()
        page: str | None = None
        while True:
            params = {
                "fields": "nextPageToken,permissions(type,emailAddress,displayName,deleted)",
                "supportsAllDrives": "true",
                "pageSize": "100",
            }
            if page:
                params["pageToken"] = page
            data = self._json(f"/files/{quote(file.path, safe='')}/permissions", params)
            for perm in data.get("permissions", []):
                if perm.get("deleted"):
                    continue
                kind = perm.get("type")
                if kind == "user":
                    email = str(perm.get("emailAddress") or "").lower()
                    if not email:
                        return SourceAcl(skip=SkipReason.ACL_UNRESOLVABLE)
                    if email != self._own_email:
                        emails.add(email)
                elif kind == "group":
                    name = str(perm.get("displayName") or "")
                    if not name:
                        return SourceAcl(skip=SkipReason.ACL_UNRESOLVABLE)
                    groups.add(name)
                else:
                    # anyone-with-the-link, domain-wide, or any kind not recognised here.
                    return SourceAcl(skip=SkipReason.ACL_UNRESOLVABLE)
            page = data.get("nextPageToken")
            if not page:
                break
        return SourceAcl(emails=tuple(sorted(emails)), groups=tuple(sorted(groups)))
