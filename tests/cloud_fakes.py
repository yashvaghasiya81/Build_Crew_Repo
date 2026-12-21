"""Fake Google Drive and Microsoft Graph APIs for spec 008 tests (synthetic data only).

The fakes answer the same URLs the connectors call, through `httpx.MockTransport`, so the
tests run without a network or a tenant. Files are built in memory; the Office and PDF
samples are generated with the real libraries.
"""

import io
import re
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from rag.ingestion.connectors.gdrive import GDriveConnector
from rag.ingestion.connectors.onedrive import OneDriveConnector
from rag.ingestion.settings import SourceCredentials

FOLDER_ID = "FOLDER000000000001"
DRIVE_ID = "b!DRIVE000000000000001"

Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class CloudFile:
    id: str
    name: str
    content: bytes
    # Drive: {"type": "user", "emailAddress": ...} / {"type": "group", "displayName": ...}
    # Graph: {"grantedToV2": {"user": {"email": ...}}} / {"link": {"scope": "anonymous"}} ...
    perms: list[dict[str, Any]] = field(default_factory=list)


def json_response(body: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


class FakeDrive:
    """Google Drive v3: one folder listing, per-file permissions, media download."""

    def __init__(self, files: Sequence[CloudFile], folder: str = FOLDER_ID) -> None:
        self.files = {f.id: f for f in files}
        self.folder = folder
        self.fail_listing = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/drive/v3/files":
            if self.fail_listing:
                return httpx.Response(503)
            listing = [
                {"id": f.id, "name": f.name, "mimeType": "application/octet-stream"}
                for f in self.files.values()
            ]
            return json_response({"files": listing})
        match = re.fullmatch(r"/drive/v3/files/([^/]+)(/permissions)?", path)
        if match is None or match.group(1) not in self.files:
            return httpx.Response(404)
        file = self.files[match.group(1)]
        if match.group(2):
            return json_response({"permissions": file.perms})
        return httpx.Response(200, content=file.content)

    def connector(
        self, account: str = "svc@example-project.iam.gserviceaccount.com"
    ) -> GDriveConnector:
        c = _gdrive_with_key(self.folder)
        c._client = httpx.Client(transport=httpx.MockTransport(self.handler))
        c._token = "test-token"
        c._own_email = account
        c.load = lambda: None  # type: ignore[method-assign]  # token is set above
        return c


def _gdrive_with_key(folder: str) -> GDriveConnector:
    # The key file is never read: each fake sets the token directly and skips `load()`.
    return GDriveConnector(folder, Path("unused-key.json"))


class FakeGraph:
    """Microsoft Graph: folder children, per-item permissions, content download."""

    def __init__(self, files: Sequence[CloudFile]) -> None:
        self.files = {f.id: f for f in files}
        self.token_status = 200
        self.fail_listing = False
        self.token_body: dict[str, Any] = {"access_token": "test-token"}

    def handler(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "login.microsoftonline.com":
            if self.token_status != 200:
                return httpx.Response(self.token_status, text="rejected: " + "FAKE-CLIENT-SECRET")
            return json_response(self.token_body)
        if self.fail_listing and path.endswith("/children"):
            return httpx.Response(503)
        if path == f"/v1.0/drives/{DRIVE_ID}/items/root/children":
            value = [self._item(f) for f in self.files.values()]
            return json_response({"value": value})
        match = re.fullmatch(
            rf"/v1\.0/drives/{re.escape(DRIVE_ID)}/items/([^/]+)(/permissions|/content)?", path
        )
        if match is None or match.group(1) not in self.files:
            return httpx.Response(404)
        file = self.files[match.group(1)]
        if match.group(2) == "/permissions":
            return json_response({"value": file.perms})
        if match.group(2) == "/content":
            return httpx.Response(200, content=file.content)
        return httpx.Response(404)

    @staticmethod
    def _item(f: CloudFile) -> dict[str, Any]:
        return {"id": f.id, "name": f.name, "file": {}}

    def connector(self) -> OneDriveConnector:
        creds = SourceCredentials(
            onedrive_tenant_id="example-tenant",
            onedrive_client_id="example-client",
            onedrive_client_secret="FAKE-CLIENT-SECRET",  # type: ignore[arg-type]
        )
        c = OneDriveConnector(DRIVE_ID, "/", creds)
        c._client = httpx.Client(transport=httpx.MockTransport(self.handler), follow_redirects=True)
        c._token = "test-token"
        c.load = lambda: None  # type: ignore[method-assign]  # token is set above
        return c


# --- sample files, generated with the real libraries ----------------------------------------


def docx_bytes(paragraphs: Sequence[str]) -> bytes:
    import docx

    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def pptx_bytes(texts: Sequence[str]) -> bytes:
    from pptx import Presentation

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = " ".join(texts)
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def xlsx_bytes(rows: Sequence[Sequence[str]]) -> bytes:
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    for row in rows:
        sheet.append(list(row))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def zip_bomb_docx() -> bytes:
    """A zip whose one member expands to 80 MB of zeros from a few kilobytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", b"\x00" * (80 * 1024 * 1024))
    return buffer.getvalue()


def xxe_docx(secret_path: str) -> bytes:
    """A DOCX whose document.xml declares an external entity pointing at `secret_path`."""
    base = docx_bytes(["placeholder"])
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<!DOCTYPE d [<!ENTITY xxe SYSTEM "{secret_path}">]>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>&xxe;</w:t></w:r></w:p></w:body></w:document>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            data = xml.encode("utf-8") if info.filename == "word/document.xml" else src.read(info)
            dst.writestr(info.filename, data)
    return out.getvalue()
