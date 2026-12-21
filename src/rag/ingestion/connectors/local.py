"""Connector for a local source folder (spec 002, FR-011, FR-012, FR-056).

Lists every regular file under the root, never the access manifest, never a symlink and
never anything that resolves outside the root, so neither a manifest entry nor a link
can pull in files from elsewhere (e.g. the canary register).
"""

import os
from pathlib import Path

from rag.ingestion.base import (
    FileKind,
    Manifest,
    ManifestUnusable,
    SkipReason,
    SourceAcl,
    SourceFile,
    SourceMissing,
)
from rag.ingestion.manifest import parse_manifest
from rag.ingestion.parse import DOCUMENT_SUFFIXES, suffix

TABLE_SUFFIXES = frozenset({".csv"})
DEFAULT_MANIFEST = "_access.yaml"


def kind_of(path: str) -> FileKind:
    ext = suffix(path)
    if ext in DOCUMENT_SUFFIXES:
        return FileKind.DOCUMENT
    if ext in TABLE_SUFFIXES:
        return FileKind.TABLE
    return FileKind.UNSUPPORTED


def _is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


class LocalConnector:
    source = "local"

    def __init__(self, root: Path, manifest_name: str = DEFAULT_MANIFEST) -> None:
        self.root = Path(root)
        self.manifest_name = manifest_name
        self._manifest: Manifest | None = None

    @property
    def manifest(self) -> Manifest:
        if self._manifest is None:
            self._manifest = self.read_manifest()
        return self._manifest

    def load(self) -> None:
        """Read the manifest once per sync; `ManifestUnusable` aborts the sync and a missing
        folder raises `SourceMissing` (FR-024)."""
        if not self.root.is_dir():
            raise SourceMissing("source folder does not exist")
        self._manifest = self.read_manifest()

    def read_acl(self, file: SourceFile) -> SourceAcl:
        """Grants from `_access.yaml` (spec 002): no entry or an unreadable entry skips the file."""
        manifest = self.manifest
        if file.path in manifest.unreadable:
            return SourceAcl(skip=SkipReason.UNREADABLE_ENTRY)
        entry = manifest.documents.get(file.path)
        if entry is None:
            return SourceAcl(skip=SkipReason.NO_MANIFEST_ENTRY)
        return SourceAcl(emails=entry.users, groups=entry.groups)

    def list_files(self) -> list[SourceFile]:
        if not self.root.is_dir():
            raise SourceMissing("source folder does not exist")
        real_root = self.root.resolve()
        files: list[SourceFile] = []
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            here = Path(dirpath)
            dirnames[:] = sorted(d for d in dirnames if not _is_link(here / d))
            for name in filenames:
                full = here / name
                if _is_link(full) or not full.is_file():
                    continue
                if not full.resolve().is_relative_to(real_root):
                    continue
                rel = full.relative_to(self.root).as_posix()
                if rel == self.manifest_name:
                    continue
                files.append(SourceFile(rel, kind_of(rel)))
        return sorted(files, key=lambda f: f.path)

    def read_manifest(self) -> Manifest:
        path = self.root / self.manifest_name
        if _is_link(path) or not path.is_file():
            raise ManifestUnusable("manifest is missing")
        try:
            data = path.read_bytes()
        except OSError:
            raise ManifestUnusable("manifest cannot be read") from None
        return parse_manifest(data)

    def read_bytes(self, file: SourceFile) -> bytes:
        return (self.root / file.path).read_bytes()
