"""The access manifest: who may see each source file (spec 002, FR-012, FR-028, FR-054).

Parsing has two stages, matching the spec's two terms:

1. The whole file. If it is not YAML, has a duplicate key anywhere, is not a mapping, has
   an unknown top-level key, `version` is not the integer 1, or `documents`/`tables` is
   present but not a list, the manifest is *unparseable as a whole*: `ManifestUnusable`,
   and the sync aborts without changing anything (FR-054).
2. Each entry alone. A malformed entry, a bad path or a path listed twice makes only that
   path *unreadable* (FR-028): its file fails closed and every other entry still applies.

Types are checked strictly, so YAML 1.1 coercions (`NO` -> False, `on` -> True, `123`)
can never turn into a principal, and nothing is defaulted: a missing `users` or `groups`
is an error, not "nobody". Error messages never repeat manifest content (FR-041).
"""

from collections.abc import Hashable
from typing import Any

import yaml
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode

from rag.ingestion.base import DocumentEntry, Manifest, ManifestUnusable, TableEntry

VERSION = 1
TOP_LEVEL_KEYS = frozenset({"version", "documents", "tables"})
DOCUMENT_KEYS = frozenset({"path", "users", "groups"})
TABLE_KEYS = frozenset({"path", "table"})


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects a mapping with the same key twice (PyYAML keeps the last)."""

    def construct_mapping(self, node: MappingNode, deep: bool = False) -> dict[Hashable, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise ConstructorError(None, None, "duplicate key", key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def is_valid_path(path: str) -> bool:
    """Relative, normalized POSIX path inside the source root."""
    if not path or "\\" in path or path.startswith("/"):
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


def _is_str_list(value: object) -> bool:
    return type(value) is list and all(type(item) is str for item in value)


def _load(data: bytes) -> dict[str, Any]:
    try:
        loaded = yaml.load(data.decode("utf-8"), Loader=_UniqueKeyLoader)
    except (UnicodeDecodeError, yaml.YAMLError):
        # The YAML error quotes the offending line, which may name people: drop it.
        raise ManifestUnusable("manifest is not valid YAML") from None
    if type(loaded) is not dict:
        raise ManifestUnusable("manifest is not a mapping")
    if not set(loaded) <= TOP_LEVEL_KEYS:
        raise ManifestUnusable("manifest has an unknown top-level key")
    if type(loaded.get("version")) is not int or loaded["version"] != VERSION:
        raise ManifestUnusable("manifest version must be 1")
    for key in ("documents", "tables"):
        if key in loaded and type(loaded[key]) is not list:
            raise ManifestUnusable(f"manifest {key} must be a list")
    return loaded


def _entry_path(entry: object) -> str | None:
    if type(entry) is dict and type(entry.get("path")) is str:
        return str(entry["path"])
    return None


def _document(entry: dict[str, Any]) -> DocumentEntry | None:
    if set(entry) != DOCUMENT_KEYS:
        return None
    if not (_is_str_list(entry["users"]) and _is_str_list(entry["groups"])):
        return None
    return DocumentEntry(entry["path"], tuple(entry["users"]), tuple(entry["groups"]))


def _table(entry: dict[str, Any]) -> TableEntry | None:
    if set(entry) != TABLE_KEYS or type(entry["table"]) is not str:
        return None
    return TableEntry(entry["path"], entry["table"])


def parse_manifest(data: bytes) -> Manifest:
    loaded = _load(data)
    raw_documents: list[object] = loaded.get("documents") or []
    raw_tables: list[object] = loaded.get("tables") or []

    # Every path named more than once, by any entry, valid or not, fails closed.
    counts: dict[str, int] = {}
    for entry in [*raw_documents, *raw_tables]:
        path = _entry_path(entry)
        if path is not None:
            counts[path] = counts.get(path, 0) + 1

    documents: dict[str, DocumentEntry] = {}
    tables: dict[str, TableEntry] = {}
    unreadable: set[str] = set()

    for raw, parse in ((raw_documents, _document), (raw_tables, _table)):
        for entry in raw:
            path = _entry_path(entry)
            if path is None:
                continue  # no usable path: nothing it could apply to
            assert type(entry) is dict
            parsed = parse(entry) if counts[path] == 1 and is_valid_path(path) else None
            if parsed is None:
                unreadable.add(path)
            elif isinstance(parsed, DocumentEntry):
                documents[path] = parsed
            else:
                tables[path] = parsed

    return Manifest(documents=documents, tables=tables, unreadable=frozenset(unreadable))
