"""Local folder connector (spec 002, T013: FR-011, FR-012, FR-054, FR-056).

`LocalConnector(root)` lists every file under the source root (recursively, POSIX relative
paths, sorted), never the access manifest itself, never a symlink or anything that resolves
outside the root, and reads each document's access from its manifest entry.

`LocalConnector` is imported inside each test so that, until `rag.ingestion.connectors.local`
exists, every test fails on its own with `ModuleNotFoundError`. Synthetic data only.
"""

import os
from pathlib import Path
from typing import Any

import pytest

from rag.ingestion.base import (
    DocumentEntry,
    FileKind,
    ManifestUnusable,
    SourceFile,
    SourceMissing,
    TableEntry,
)
from tests.conftest import MANIFEST_NAME, WriteSource

ALICE = "alice@example.com"

EMPTY_MANIFEST: dict[str, Any] = {"version": 1, "documents": [], "tables": []}


def _connector(root: Path, **kwargs: Any) -> Any:
    from rag.ingestion.connectors.local import LocalConnector

    return LocalConnector(root, **kwargs)


def _paths(connector: Any) -> list[str]:
    return [f.path for f in connector.list_files()]


def _symlink(link: Path, target: Path, *, is_dir: bool = False) -> None:
    """Create a symlink or skip the test (Windows without Developer Mode/admin can't)."""
    try:
        os.symlink(target, link, target_is_directory=is_dir)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"cannot create symlinks on this system: {type(exc).__name__}")


# --- Listing (FR-011) ------------------------------------------------------------------


@pytest.mark.spec("002", "FR-011")
def test_lists_all_files_recursively(write_source: WriteSource) -> None:
    root = write_source(
        {
            "top.md": "top",
            "hr/policy.txt": "policy",
            "hr/deep/er/notes.md": "deep",
            "tables/leave_records.csv": "owner_email\n",
        },
        EMPTY_MANIFEST,
    )
    assert _paths(_connector(root)) == [
        "hr/deep/er/notes.md",
        "hr/policy.txt",
        "tables/leave_records.csv",
        "top.md",
    ]


@pytest.mark.spec("002", "FR-011")
def test_listing_is_sorted_by_path(write_source: WriteSource) -> None:
    root = write_source({"b.md": "b", "a/z.md": "z", "a.md": "a", "c/a.md": "c"}, EMPTY_MANIFEST)
    paths = _paths(_connector(root))
    assert paths == sorted(paths)
    assert set(paths) == {"a.md", "a/z.md", "b.md", "c/a.md"}


@pytest.mark.spec("002", "FR-011")
def test_listed_paths_are_relative_posix(write_source: WriteSource) -> None:
    root = write_source({"x/y/z.md": "z"}, EMPTY_MANIFEST)
    files = _connector(root).list_files()
    assert files == [SourceFile(path="x/y/z.md", kind=FileKind.DOCUMENT)]
    assert "\\" not in files[0].path
    assert not files[0].path.startswith("/")


@pytest.mark.spec("002", "FR-011")
def test_lists_unsupported_files_too(write_source: WriteSource) -> None:
    # Unsupported files are listed (as UNSUPPORTED) so the sync can report them as skipped.
    root = write_source({"img/photo.bmp": b"BM", "doc.md": "d"}, EMPTY_MANIFEST)
    assert _connector(root).list_files() == [
        SourceFile(path="doc.md", kind=FileKind.DOCUMENT),
        SourceFile(path="img/photo.bmp", kind=FileKind.UNSUPPORTED),
    ]


@pytest.mark.spec("002", "FR-011")
def test_empty_folder_lists_nothing(write_source: WriteSource) -> None:
    root = write_source({}, EMPTY_MANIFEST)
    assert _connector(root).list_files() == []


@pytest.mark.spec("002", "FR-011")
def test_directories_are_not_listed_as_files(write_source: WriteSource) -> None:
    root = write_source({"sub/a.md": "a"}, EMPTY_MANIFEST)
    (root / "empty_dir").mkdir()
    assert _paths(_connector(root)) == ["sub/a.md"]


@pytest.mark.spec("002", "FR-011")
@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("a.pdf", FileKind.DOCUMENT),
        ("a.PDF", FileKind.DOCUMENT),
        ("a.txt", FileKind.DOCUMENT),
        ("a.Txt", FileKind.DOCUMENT),
        ("a.md", FileKind.DOCUMENT),
        ("a.MD", FileKind.DOCUMENT),
        ("a.csv", FileKind.TABLE),
        ("a.CSV", FileKind.TABLE),
        ("a.docx", FileKind.DOCUMENT),  # spec 008 adds Office formats
        ("a.pptx", FileKind.DOCUMENT),
        ("a.xlsx", FileKind.DOCUMENT),
        ("a.html", FileKind.DOCUMENT),
        ("a.png", FileKind.DOCUMENT),  # spec 022 adds images
        ("a.JPG", FileKind.DOCUMENT),
        ("a.bmp", FileKind.UNSUPPORTED),
        ("a.yaml", FileKind.UNSUPPORTED),
        ("noextension", FileKind.UNSUPPORTED),
        ("a.md.bak", FileKind.UNSUPPORTED),
    ],
)
def test_kind_by_extension(write_source: WriteSource, name: str, kind: FileKind) -> None:
    root = write_source({f"dir/{name}": b"x"}, EMPTY_MANIFEST)
    assert _connector(root).list_files() == [SourceFile(path=f"dir/{name}", kind=kind)]


@pytest.mark.spec("002", "FR-011")
def test_root_attribute_is_the_source_folder(source_dir: Path) -> None:
    assert _connector(source_dir).root == source_dir


@pytest.mark.spec("002", "FR-011")
def test_read_bytes_returns_file_content(write_source: WriteSource) -> None:
    content = b"line one\r\nline two\n\x00binary"
    root = write_source({"sub/raw.txt": content}, EMPTY_MANIFEST)
    connector = _connector(root)
    (file,) = connector.list_files()
    assert connector.read_bytes(file) == content


# --- Missing source folder --------------------------------------------------------------


@pytest.mark.spec("002", "FR-011")
def test_missing_root_raises_source_missing(tmp_path: Path) -> None:
    with pytest.raises(SourceMissing):
        _connector(tmp_path / "does-not-exist").list_files()


@pytest.mark.spec("002", "FR-011")
def test_root_that_is_a_file_raises_source_missing(tmp_path: Path) -> None:
    not_a_dir = tmp_path / "file.md"
    not_a_dir.write_text("x", encoding="utf-8")
    with pytest.raises(SourceMissing):
        _connector(not_a_dir).list_files()


# --- The manifest is never a source file (FR-056) --------------------------------------


@pytest.mark.spec("002", "FR-056")
def test_manifest_is_not_listed(write_source: WriteSource) -> None:
    root = write_source({"a.md": "a"}, EMPTY_MANIFEST)
    assert (root / MANIFEST_NAME).is_file()
    assert _paths(_connector(root)) == ["a.md"]


@pytest.mark.spec("002", "FR-056")
def test_manifest_listing_itself_is_still_not_listed(write_source: WriteSource) -> None:
    # Even a manifest that names itself as a document never becomes a source file.
    manifest = {
        "version": 1,
        "documents": [{"path": MANIFEST_NAME, "users": [ALICE], "groups": []}],
    }
    root = write_source({}, manifest)
    assert _connector(root).list_files() == []


@pytest.mark.spec("002", "FR-056")
def test_custom_manifest_name_is_excluded_and_read(source_dir: Path) -> None:
    (source_dir / "acl.yaml").write_text(
        "version: 1\ndocuments:\n  - path: a.md\n    users: []\n    groups: [HR]\n",
        encoding="utf-8",
    )
    (source_dir / "a.md").write_text("a", encoding="utf-8")
    connector = _connector(source_dir, manifest_name="acl.yaml")
    assert _paths(connector) == ["a.md"]
    assert connector.read_manifest().documents == {
        "a.md": DocumentEntry(path="a.md", users=(), groups=("HR",))
    }


# --- Symlinks and paths outside the root (FR-011 scope, plan "Manifest paths") ----------


@pytest.mark.spec("002", "FR-011")
def test_symlinked_file_pointing_outside_root_is_skipped(
    write_source: WriteSource, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "canaries.md"
    secret.write_text("CANARY-SYNTHETIC", encoding="utf-8")
    root = write_source({"a.md": "a"}, EMPTY_MANIFEST)
    connector = _connector(root)
    _symlink(root / "leak.md", secret)
    assert _paths(connector) == ["a.md"]


@pytest.mark.spec("002", "FR-011")
def test_symlinked_directory_pointing_outside_root_is_skipped(
    write_source: WriteSource, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    (outside / "nested").mkdir(parents=True)
    (outside / "nested" / "secret.md").write_text("CANARY-SYNTHETIC", encoding="utf-8")
    root = write_source({"a.md": "a"}, EMPTY_MANIFEST)
    connector = _connector(root)
    _symlink(root / "linked", outside, is_dir=True)
    assert _paths(connector) == ["a.md"]


@pytest.mark.spec("002", "FR-011")
def test_symlink_inside_root_is_skipped(write_source: WriteSource) -> None:
    # Symlinks are skipped outright, even when their target is inside the root.
    root = write_source({"real.md": "real"}, EMPTY_MANIFEST)
    connector = _connector(root)
    _symlink(root / "alias.md", root / "real.md")
    assert _paths(connector) == ["real.md"]


@pytest.mark.spec("002", "FR-056")
def test_symlink_to_manifest_is_skipped(write_source: WriteSource) -> None:
    root = write_source({}, EMPTY_MANIFEST)
    connector = _connector(root)
    _symlink(root / "manifest-copy.md", root / MANIFEST_NAME)
    assert connector.list_files() == []


# --- Reading access from the manifest (FR-012, FR-054) ---------------------------------


@pytest.mark.spec("002", "FR-012")
def test_reads_access_from_manifest_entry(write_source: WriteSource) -> None:
    manifest = {
        "version": 1,
        "documents": [
            {"path": "private/alice.md", "users": [ALICE], "groups": []},
            {"path": "hr/policy.pdf", "users": [], "groups": ["HR", "Sales"]},
        ],
        "tables": [{"path": "tables/leave_records.csv", "table": "leave_records"}],
    }
    root = write_source(
        {"private/alice.md": "a", "hr/policy.pdf": b"%PDF", "tables/leave_records.csv": "x\n"},
        manifest,
    )
    result = _connector(root).read_manifest()
    assert result.documents == {
        "private/alice.md": DocumentEntry(path="private/alice.md", users=(ALICE,), groups=()),
        "hr/policy.pdf": DocumentEntry(path="hr/policy.pdf", users=(), groups=("HR", "Sales")),
    }
    assert result.tables == {
        "tables/leave_records.csv": TableEntry(
            path="tables/leave_records.csv", table="leave_records"
        )
    }
    assert result.unreadable == frozenset()


@pytest.mark.spec("002", "FR-028")
def test_read_manifest_reports_unreadable_entry(write_source: WriteSource) -> None:
    manifest = (
        "version: 1\n"
        "documents:\n"
        "  - path: ok.md\n    users: []\n    groups: [HR]\n"
        "  - path: bad.md\n    users: NO\n    groups: []\n"
    )
    root = write_source({"ok.md": "ok", "bad.md": "bad"}, manifest)
    result = _connector(root).read_manifest()
    assert set(result.documents) == {"ok.md"}
    assert result.unreadable == frozenset({"bad.md"})


@pytest.mark.spec("002", "FR-054")
def test_absent_manifest_raises_manifest_unusable(write_source: WriteSource) -> None:
    root = write_source({"a.md": "a"}, None)
    with pytest.raises(ManifestUnusable):
        _connector(root).read_manifest()


@pytest.mark.spec("002", "FR-054")
def test_manifest_that_is_a_directory_raises_manifest_unusable(source_dir: Path) -> None:
    (source_dir / MANIFEST_NAME).mkdir()
    with pytest.raises(ManifestUnusable):
        _connector(source_dir).read_manifest()


@pytest.mark.spec("002", "FR-054")
def test_unparseable_manifest_raises_manifest_unusable(write_source: WriteSource) -> None:
    root = write_source({"a.md": "a"}, "version: 1\ndocuments: [\n")
    with pytest.raises(ManifestUnusable):
        _connector(root).read_manifest()


@pytest.mark.spec("002", "FR-054")
def test_manifest_with_wrong_version_raises_manifest_unusable(write_source: WriteSource) -> None:
    root = write_source({"a.md": "a"}, {"version": 2, "documents": []})
    with pytest.raises(ManifestUnusable):
        _connector(root).read_manifest()
