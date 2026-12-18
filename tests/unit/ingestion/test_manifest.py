"""Access manifest parsing (spec 002, T012: FR-012, FR-028, FR-054).

Two kinds of failure, kept apart on purpose:

- the manifest is unparseable *as a whole* (no entry in it can be located) ->
  `ManifestUnusable`, and the sync aborts with nothing changed (FR-054);
- one entry is malformed -> only that entry's path lands in `Manifest.unreadable`, so only
  that file fails closed (FR-028), and every other entry still parses.

`parse_manifest` is imported inside each test so that, until `rag.ingestion.manifest`
exists, every test fails on its own with `ModuleNotFoundError`. Synthetic data only.
"""

import textwrap

import pytest

from rag.ingestion.base import DocumentEntry, Manifest, ManifestUnusable, TableEntry

ALICE = "alice@example.com"
BOB = "bob@example.com"


def _parse(yaml_text: str | bytes) -> Manifest:
    from rag.ingestion.manifest import parse_manifest

    data = yaml_text if isinstance(yaml_text, bytes) else textwrap.dedent(yaml_text).encode()
    result: Manifest = parse_manifest(data)
    return result


def _assert_unreadable_only(manifest: Manifest, path: str) -> None:
    """`path` is unreadable and in neither valid-entry dict (a path is in exactly one)."""
    assert path in manifest.unreadable
    assert path not in manifest.documents
    assert path not in manifest.tables


# A valid entry placed next to each malformed one: it must survive the bad entry (FR-028).
GOOD_DOC = """\
  - path: hr/good.md
    users: []
    groups: [HR]
"""


def _with_bad_document(bad_entry: str) -> str:
    return "version: 1\ndocuments:\n" + GOOD_DOC + textwrap.indent(textwrap.dedent(bad_entry), "  ")


def _assert_good_doc_survives(manifest: Manifest) -> None:
    assert manifest.documents["hr/good.md"] == DocumentEntry(
        path="hr/good.md", users=(), groups=("HR",)
    )


# --- Valid manifests -------------------------------------------------------------------


@pytest.mark.spec("002", "FR-012")
def test_document_entry_parsed_with_users_and_groups() -> None:
    manifest = _parse(
        f"""\
        version: 1
        documents:
          - path: private/alice.md
            users: [{ALICE}, {BOB}]
            groups: [HR, Sales]
        """
    )
    assert manifest.documents == {
        "private/alice.md": DocumentEntry(
            path="private/alice.md", users=(ALICE, BOB), groups=("HR", "Sales")
        )
    }
    assert manifest.tables == {}
    assert manifest.unreadable == frozenset()


@pytest.mark.spec("002", "FR-012")
def test_document_entry_with_empty_access_lists_is_valid() -> None:
    manifest = _parse(
        """\
        version: 1
        documents:
          - path: nobody.md
            users: []
            groups: []
        """
    )
    assert manifest.documents == {"nobody.md": DocumentEntry(path="nobody.md", users=(), groups=())}
    assert manifest.unreadable == frozenset()


@pytest.mark.spec("002", "FR-012")
def test_table_entry_parsed() -> None:
    manifest = _parse(
        """\
        version: 1
        tables:
          - path: tables/leave_records.csv
            table: leave_records
        """
    )
    assert manifest.tables == {
        "tables/leave_records.csv": TableEntry(
            path="tables/leave_records.csv", table="leave_records"
        )
    }
    assert manifest.documents == {}
    assert manifest.unreadable == frozenset()


@pytest.mark.spec("002", "FR-012")
def test_plan_example_manifest_parses_fully() -> None:
    manifest = _parse(
        f"""\
        version: 1
        documents:
          - path: hr/leave-policy.pdf
            users: []
            groups: [HR]
          - path: private/alice.md
            users: [{ALICE}]
            groups: []
        tables:
          - path: tables/leave_records.csv
            table: leave_records
        """
    )
    assert set(manifest.documents) == {"hr/leave-policy.pdf", "private/alice.md"}
    assert manifest.documents["hr/leave-policy.pdf"].groups == ("HR",)
    assert manifest.documents["private/alice.md"].users == (ALICE,)
    assert set(manifest.tables) == {"tables/leave_records.csv"}
    assert manifest.unreadable == frozenset()


@pytest.mark.spec("002", "FR-012")
def test_missing_documents_and_tables_mean_empty() -> None:
    manifest = _parse("version: 1\n")
    assert manifest == Manifest(documents={}, tables={}, unreadable=frozenset())


@pytest.mark.spec("002", "FR-012")
def test_quoted_yaml_keywords_are_plain_strings() -> None:
    # Quoted, `NO` and `on` are just a user email and a group name, not booleans.
    manifest = _parse(
        """\
        version: 1
        documents:
          - path: quoted.md
            users: ["NO"]
            groups: ["on"]
        """
    )
    assert manifest.documents["quoted.md"] == DocumentEntry(
        path="quoted.md", users=("NO",), groups=("on",)
    )


# --- Whole-manifest failures: ManifestUnusable (FR-054) --------------------------------


WHOLE_MANIFEST_FAILURES: dict[str, str | bytes] = {
    "not_yaml": "version: 1\ndocuments: [\n  - path: a.md\n",
    "tab_indented_yaml": "version: 1\ndocuments:\n\t- path: a.md\n",
    "not_utf8": b"version: 1\ndocuments:\n  - path: \xff\xfe.md\n",
    "empty_file": "",
    "top_level_list": "- version: 1\n",
    "top_level_scalar": "just a string\n",
    "top_level_null": "~\n",
    "duplicate_top_level_key": (
        "version: 1\n"
        "documents:\n  - {path: a.md, users: [], groups: [HR]}\n"
        "documents:\n  - {path: b.md, users: [], groups: [HR]}\n"
    ),
    "duplicate_version_key": "version: 1\nversion: 1\n",
    "duplicate_key_inside_entry": (
        "version: 1\ndocuments:\n  - path: a.md\n    path: b.md\n    users: []\n    groups: [HR]\n"
    ),
    "duplicate_key_inside_flow_entry": (
        "version: 1\ndocuments:\n  - {path: a.md, users: [], users: [], groups: []}\n"
    ),
    "version_string": 'version: "1"\n',
    "version_true": "version: true\n",
    "version_2": "version: 2\n",
    "version_0": "version: 0\n",
    "version_missing": "documents: []\n",
    "version_null": "version: ~\n",
    "documents_mapping": "version: 1\ndocuments:\n  path: a.md\n  users: []\n  groups: []\n",
    "documents_string": "version: 1\ndocuments: a.md\n",
    "documents_null": "version: 1\ndocuments:\n",
    "tables_mapping": "version: 1\ntables:\n  path: t.csv\n  table: leave_records\n",
    "tables_string": "version: 1\ntables: t.csv\n",
    "unknown_top_level_key": "version: 1\ndocuments: []\ndefaults:\n  groups: [HR]\n",
}


@pytest.mark.spec("002", "FR-054")
@pytest.mark.parametrize(
    "text", list(WHOLE_MANIFEST_FAILURES.values()), ids=list(WHOLE_MANIFEST_FAILURES)
)
def test_manifest_unparseable_as_a_whole_raises(text: str | bytes) -> None:
    from rag.ingestion.manifest import parse_manifest

    data = text if isinstance(text, bytes) else text.encode()
    with pytest.raises(ManifestUnusable):
        parse_manifest(data)


# --- Per-entry failures: only that path is unreadable (FR-028) -------------------------


BAD_DOCUMENT_ENTRIES: dict[str, tuple[str, str]] = {
    # name: (path, entry yaml)
    "users_coerced_bool": ("a.md", "- path: a.md\n  users: NO\n  groups: []\n"),
    "groups_item_coerced_bool": ("a.md", "- path: a.md\n  users: []\n  groups: [on]\n"),
    "users_item_coerced_bool": ("a.md", "- path: a.md\n  users: [yes]\n  groups: []\n"),
    "users_item_int": ("a.md", "- path: a.md\n  users: [123]\n  groups: []\n"),
    "groups_item_null": ("a.md", "- path: a.md\n  users: []\n  groups: [~]\n"),
    "groups_item_list": ("a.md", "- path: a.md\n  users: []\n  groups: [[HR]]\n"),
    "users_is_string": ("a.md", f"- path: a.md\n  users: {ALICE}\n  groups: []\n"),
    "groups_is_mapping": ("a.md", "- path: a.md\n  users: []\n  groups: {HR: 1}\n"),
    "users_null": ("a.md", "- path: a.md\n  users:\n  groups: []\n"),
    "missing_users": ("a.md", "- path: a.md\n  groups: [HR]\n"),
    "missing_groups": ("a.md", f"- path: a.md\n  users: [{ALICE}]\n"),
    "missing_both": ("a.md", "- path: a.md\n"),
    "extra_key": ("a.md", "- path: a.md\n  users: []\n  groups: [HR]\n  owner: x\n"),
    "table_key_on_document": ("a.md", "- path: a.md\n  users: []\n  groups: []\n  table: t\n"),
}


@pytest.mark.spec("002", "FR-028")
@pytest.mark.parametrize(
    ("path", "entry"), list(BAD_DOCUMENT_ENTRIES.values()), ids=list(BAD_DOCUMENT_ENTRIES)
)
def test_malformed_document_entry_is_unreadable(path: str, entry: str) -> None:
    manifest = _parse(_with_bad_document(entry))
    _assert_unreadable_only(manifest, path)
    _assert_good_doc_survives(manifest)


BAD_PATHS: dict[str, str] = {
    "parent_segment": "../x.md",
    "parent_segment_inside": "a/../b.md",
    "trailing_parent": "a/..",
    "absolute": "/abs.md",
    "backslash": "a\\b.md",
    "dot_segment": "a/./b.md",
    "leading_dot_segment": "./a.md",
    "double_slash": "a//b.md",
    "empty": "",
    "dot": ".",
}


@pytest.mark.spec("002", "FR-028")
@pytest.mark.parametrize("bad_path", list(BAD_PATHS.values()), ids=list(BAD_PATHS))
def test_document_entry_with_bad_path_is_unreadable(bad_path: str) -> None:
    # Written as a JSON-style double-quoted YAML scalar so the backslash survives as one char.
    quoted = '"' + bad_path.replace("\\", "\\\\") + '"'
    manifest = _parse(_with_bad_document(f"- path: {quoted}\n  users: []\n  groups: [HR]\n"))
    _assert_unreadable_only(manifest, bad_path)
    _assert_good_doc_survives(manifest)


@pytest.mark.spec("002", "FR-028")
@pytest.mark.parametrize("bad_path", list(BAD_PATHS.values()), ids=list(BAD_PATHS))
def test_table_entry_with_bad_path_is_unreadable(bad_path: str) -> None:
    quoted = '"' + bad_path.replace("\\", "\\\\") + '"'
    manifest = _parse(
        "version: 1\n"
        "tables:\n"
        "  - path: tables/good.csv\n"
        "    table: leave_records\n"
        f"  - path: {quoted}\n"
        "    table: leave_records\n"
    )
    _assert_unreadable_only(manifest, bad_path)
    assert set(manifest.tables) == {"tables/good.csv"}


BAD_TABLE_ENTRIES: dict[str, str] = {
    "missing_table": "- path: t.csv\n",
    "table_int": "- path: t.csv\n  table: 5\n",
    "table_bool": "- path: t.csv\n  table: no\n",
    "table_list": "- path: t.csv\n  table: [leave_records]\n",
    "extra_key": "- path: t.csv\n  table: leave_records\n  groups: [HR]\n",
}


@pytest.mark.spec("002", "FR-028")
@pytest.mark.parametrize("entry", list(BAD_TABLE_ENTRIES.values()), ids=list(BAD_TABLE_ENTRIES))
def test_malformed_table_entry_is_unreadable(entry: str) -> None:
    manifest = _parse(
        "version: 1\n"
        "tables:\n"
        "  - path: tables/good.csv\n"
        "    table: leave_records\n" + textwrap.indent(entry, "  ")
    )
    _assert_unreadable_only(manifest, "t.csv")
    assert manifest.tables["tables/good.csv"] == TableEntry(
        path="tables/good.csv", table="leave_records"
    )


@pytest.mark.spec("002", "FR-028")
def test_path_listed_twice_in_documents_is_unreadable() -> None:
    manifest = _parse(
        f"""\
        version: 1
        documents:
          - path: twice.md
            users: [{ALICE}]
            groups: []
          - path: twice.md
            users: [{BOB}]
            groups: []
          - path: once.md
            users: []
            groups: [HR]
        """
    )
    _assert_unreadable_only(manifest, "twice.md")
    assert set(manifest.documents) == {"once.md"}


@pytest.mark.spec("002", "FR-028")
def test_identical_duplicate_entries_are_still_unreadable() -> None:
    # Even two byte-identical entries: a path must have exactly one entry.
    manifest = _parse(
        """\
        version: 1
        documents:
          - path: twice.md
            users: []
            groups: [HR]
          - path: twice.md
            users: []
            groups: [HR]
        """
    )
    _assert_unreadable_only(manifest, "twice.md")


@pytest.mark.spec("002", "FR-028")
def test_path_listed_in_documents_and_tables_is_unreadable() -> None:
    manifest = _parse(
        """\
        version: 1
        documents:
          - path: both.csv
            users: []
            groups: [HR]
        tables:
          - path: both.csv
            table: leave_records
        """
    )
    _assert_unreadable_only(manifest, "both.csv")


@pytest.mark.spec("002", "FR-028")
def test_path_listed_twice_in_tables_is_unreadable() -> None:
    manifest = _parse(
        """\
        version: 1
        tables:
          - path: t.csv
            table: leave_records
          - path: t.csv
            table: leave_records
        """
    )
    _assert_unreadable_only(manifest, "t.csv")


@pytest.mark.spec("002", "FR-028")
def test_duplicate_of_a_malformed_entry_is_unreadable() -> None:
    # One valid and one malformed entry for the same path: the valid one must not win.
    manifest = _parse(
        f"""\
        version: 1
        documents:
          - path: dup.md
            users: [{ALICE}]
            groups: []
          - path: dup.md
            users: NO
            groups: []
        """
    )
    _assert_unreadable_only(manifest, "dup.md")


ENTRIES_WITHOUT_USABLE_PATH: dict[str, str] = {
    "scalar_entry": "- just-a-string.md\n",
    "list_entry": "- [a.md, b.md]\n",
    "null_entry": "- ~\n",
    "path_int": "- path: 123\n  users: []\n  groups: []\n",
    "path_list": "- path: [a.md]\n  users: []\n  groups: []\n",
    "path_null": "- path:\n  users: []\n  groups: []\n",
    "missing_path": "- users: []\n  groups: [HR]\n",
}


@pytest.mark.spec("002", "FR-028")
@pytest.mark.parametrize(
    "entry", list(ENTRIES_WITHOUT_USABLE_PATH.values()), ids=list(ENTRIES_WITHOUT_USABLE_PATH)
)
def test_entry_without_usable_path_is_dropped(entry: str) -> None:
    # Nothing to locate, so nothing to mark unreadable; the rest of the manifest still parses
    # (the file it meant, if any, then has no entry and fails closed on its own).
    manifest = _parse(_with_bad_document(entry))
    assert set(manifest.documents) == {"hr/good.md"}
    assert manifest.tables == {}
    assert manifest.unreadable == frozenset()
    _assert_good_doc_survives(manifest)


@pytest.mark.spec("002", "FR-028")
def test_valid_and_unreadable_paths_never_overlap() -> None:
    manifest = _parse(
        f"""\
        version: 1
        documents:
          - path: ok.md
            users: [{ALICE}]
            groups: []
          - path: bad.md
            users: NO
            groups: []
          - path: dup.md
            users: []
            groups: []
          - path: dup.md
            users: []
            groups: []
        tables:
          - path: ok.csv
            table: leave_records
          - path: bad.csv
        """
    )
    assert set(manifest.documents) == {"ok.md"}
    assert set(manifest.tables) == {"ok.csv"}
    assert manifest.unreadable == frozenset({"bad.md", "dup.md", "bad.csv"})


@pytest.mark.spec("002", "FR-012")
def test_document_entry_access_lists_are_tuples() -> None:
    # Frozen value type: access lists must be immutable tuples, not the YAML lists.
    manifest = _parse(
        f"""\
        version: 1
        documents:
          - path: p.md
            users: [{ALICE}]
            groups: [HR]
        """
    )
    entry = manifest.documents["p.md"]
    assert isinstance(entry.users, tuple)
    assert isinstance(entry.groups, tuple)
    assert entry == DocumentEntry(path="p.md", users=(ALICE,), groups=("HR",))
