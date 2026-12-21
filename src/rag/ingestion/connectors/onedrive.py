"""OneDrive for Business source (spec 008, US2): app-only Microsoft Graph, read-only.

Auth: client-credentials flow with the application permissions `Files.Read.All` and
`Sites.Read.All`, granted by the client's administrator. Personal OneDrive is not supported
(deferred in spec 008): Graph does not accept app-only tokens for it.

Access: each item's `permissions`. A link scoped to `anonymous` or `organization` makes the
file unresolvable, so it is skipped (FR-009). A user grant needs an email; a group grant is
matched by display name; a grant with no usable identity is unresolvable (FR-010).
"""

import re
from typing import Any
from urllib.parse import quote

import httpx

from rag.ingestion.base import FileKind, SkipReason, SourceAcl, SourceFile, SourceUnreachable
from rag.ingestion.connectors.common import (
    MAX_FOLDER_DEPTH,
    TIMEOUT_SECONDS,
    document_kind,
    request,
)
from rag.ingestion.settings import SourceCredentials

GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_SCOPE = "https://graph.microsoft.com/.default"
_TENANT = re.compile(r"^[A-Za-z0-9.-]{1,100}$")
_DRIVE = re.compile(r"^[A-Za-z0-9!_.-]{1,200}$")
_ITEM = re.compile(r"^[A-Za-z0-9!_.-]{1,200}$")


def _graph_url(url: str) -> str:
    """Paging links are followed only while they stay on Graph, so the token never leaves it."""
    if not url.startswith(GRAPH + "/"):
        raise SourceUnreachable("unexpected paging link")
    return url


class OneDriveConnector:
    source = "onedrive"

    def __init__(self, drive_id: str, folder_path: str, creds: SourceCredentials) -> None:
        if not _DRIVE.match(drive_id):
            raise ValueError("onedrive drive_id is not a Graph drive id")
        if creds.onedrive_tenant_id is None or not _TENANT.match(creds.onedrive_tenant_id):
            raise ValueError("ONEDRIVE_TENANT_ID is missing or invalid")
        if creds.onedrive_client_id is None or creds.onedrive_client_secret is None:
            raise ValueError("ONEDRIVE_CLIENT_ID and ONEDRIVE_CLIENT_SECRET must be set")
        self.drive_id = drive_id
        self.folder_path = "/" + folder_path.strip("/") if folder_path.strip("/") else "/"
        self._tenant = creds.onedrive_tenant_id
        self._client_id = creds.onedrive_client_id
        self._secret = creds.onedrive_client_secret
        self._client = httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=True)
        self._token: str | None = None

    # -- session ----------------------------------------------------------------------

    def load(self) -> None:
        """Fetch an application token. Any failure is `SourceUnreachable`, with no detail."""
        response = request(
            self._client,
            "POST",
            f"https://login.microsoftonline.com/{self._tenant}/oauth2/v2.0/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._secret.get_secret_value(),
                "scope": GRAPH_SCOPE,
            },
        )
        try:
            token = response.json().get("access_token")
        except ValueError:
            token = None
        if not isinstance(token, str) or not token:
            raise SourceUnreachable("authentication failed")
        self._token = token

    def _headers(self) -> dict[str, str]:
        if self._token is None:
            raise SourceUnreachable("source not loaded")
        return {"Authorization": f"Bearer {self._token}"}

    def _json(self, url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        response = request(self._client, "GET", url, params=params, headers=self._headers())
        data = response.json()
        if not isinstance(data, dict):
            raise SourceUnreachable("unexpected source response")
        return data

    def _pages(self, url: str, params: dict[str, str] | None = None) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        next_url: str | None = url
        first = True
        while next_url:
            data = self._json(next_url, params if first else None)
            items.extend(i for i in data.get("value", []) if isinstance(i, dict))
            next_url = _graph_url(data["@odata.nextLink"]) if "@odata.nextLink" in data else None
            first = False
        return items

    # -- files ------------------------------------------------------------------------

    def _folder_id(self) -> str:
        if self.folder_path == "/":
            return "root"
        data = self._json(
            f"{GRAPH}/drives/{quote(self.drive_id, safe='')}/root:{quote(self.folder_path)}:"
        )
        item_id = data.get("id")
        if not isinstance(item_id, str) or not _ITEM.match(item_id):
            raise SourceUnreachable("folder not found")
        return item_id

    def list_files(self) -> list[SourceFile]:
        files: list[SourceFile] = []
        self._walk(self._folder_id(), files, depth=0)
        return sorted(files, key=lambda f: f.path)

    def _walk(self, folder_id: str, out: list[SourceFile], depth: int) -> None:
        if depth > MAX_FOLDER_DEPTH:
            return
        url = f"{GRAPH}/drives/{quote(self.drive_id, safe='')}/items/{folder_id}/children"
        params = {"$select": "id,name,file,folder,remoteItem", "$top": "200"}
        for item in self._pages(url, params):
            item_id, name = item.get("id"), str(item.get("name", ""))
            if not isinstance(item_id, str) or not _ITEM.match(item_id):
                continue
            if "remoteItem" in item:
                # Items shared from another drive are not followed (FR-007).
                out.append(SourceFile(item_id, FileKind.UNSUPPORTED, title=name))
            elif "folder" in item:
                self._walk(item_id, out, depth + 1)
            elif "file" in item:
                out.append(SourceFile(item_id, document_kind(name), title=name))

    def read_bytes(self, file: SourceFile) -> bytes:
        url = f"{GRAPH}/drives/{quote(self.drive_id, safe='')}/items/{file.path}/content"
        return request(self._client, "GET", url, headers=self._headers()).content

    # -- access -----------------------------------------------------------------------

    def read_acl(self, file: SourceFile) -> SourceAcl:
        url = f"{GRAPH}/drives/{quote(self.drive_id, safe='')}/items/{file.path}/permissions"
        emails: set[str] = set()
        groups: set[str] = set()
        for perm in self._pages(url):
            link = perm.get("link")
            if isinstance(link, dict) and link.get("scope") in ("anonymous", "organization"):
                return SourceAcl(skip=SkipReason.ACL_UNRESOLVABLE)
            identities = perm.get("grantedToIdentitiesV2")
            if not isinstance(identities, list):
                single = perm.get("grantedToV2")
                identities = [single] if isinstance(single, dict) else []
            for ident in identities:
                if not isinstance(ident, dict):
                    continue
                user, group = ident.get("user"), ident.get("group")
                if isinstance(user, dict):
                    email = str(user.get("email") or "").lower()
                    if not email:
                        return SourceAcl(skip=SkipReason.ACL_UNRESOLVABLE)
                    emails.add(email)
                elif isinstance(group, dict):
                    name = str(group.get("displayName") or "")
                    if not name:
                        return SourceAcl(skip=SkipReason.ACL_UNRESOLVABLE)
                    groups.add(name)
            invitation = perm.get("invitation")
            if isinstance(invitation, dict) and invitation.get("email"):
                emails.add(str(invitation["email"]).lower())
        return SourceAcl(emails=tuple(sorted(emails)), groups=tuple(sorted(groups)))
