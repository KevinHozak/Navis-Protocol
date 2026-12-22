"""Synthetic local FTS5, freshness and stdio acceptance for NAVIS-S018."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
import threading

import pytest

from services.vault_access import VaultAccessError, VaultPolicy, read_note
import services.vault_index as index
from test_vault_mcp import Wire, _link, config


@pytest.fixture
def indexed(tmp_path):
    vault = tmp_path / "fixture-vault"
    (vault / "Documentation").mkdir(parents=True)
    (vault / "Journal").mkdir()
    (vault / "Documentation" / "one.md").write_bytes(b"\xef\xbb\xbf# One\r\n## Detail\r\nred blue orchard\r\nend\r\n")
    (vault / "Journal" / "two.md").write_text("# Two\nblue distant red\n", encoding="utf-8", newline="")
    policy = VaultPolicy.from_env(config(vault))
    state = str(tmp_path / "private-state")
    built = index.rebuild_index(policy, state)
    return policy, state, built


def search(indexed, query, **extra):
    policy, state, _ = indexed
    return index.search_vault(policy, state, {"query": query, **extra})


def code(call):
    with pytest.raises(VaultAccessError) as found:
        call()
    return found.value.code


def test_keyword_phrase_and_source_spans(indexed):
    policy, state, built = indexed
    result = search(indexed, "red blue")
    assert len(result["data"]["matches"]) == 2
    phrase = search(indexed, '"red blue"')
    hit = phrase["data"]["matches"][0]
    assert len(phrase["data"]["matches"]) == 1
    assert hit["path"] == "Documentation/one.md"
    assert hit["snippet"] == "red blue orchard\r\nend\r\n"
    assert (hit["start_line"], hit["end_line"], hit["start_column"], hit["heading"]) == (3, 4, 0, "Detail")
    note = read_note(policy, {"path": hit["path"], "section": "Detail"})
    assert note["data"]["sha256"] == hit["sha256"]
    assert phrase["coverage"]["index_state"] == "current"
    assert phrase["coverage"]["generation"] == built["generation"]
    assert phrase["coverage"]["indexed_at"] == built["indexed_at"]
    assert search(indexed, "red", root="Journal")["data"]["matches"][0]["path"] == "Journal/two.md"
    assert code(lambda: search(indexed, "red", root="Bridge")) == "not_found"
    assert (Path(state) / "vault-index.db").is_file()


def test_explicit_scope_never_probes_unrelated_drive_trees(indexed, monkeypatch):
    policy, _, _ = indexed
    original = index._open_probe
    opened = []

    def probe(path):
        assert path.is_relative_to(policy.root / "Documentation"), "unrelated Drive I/O"
        opened.append(path)
        return original(path)

    monkeypatch.setattr(index, "_open_probe", probe)
    result = search(indexed, "red", root="Documentation")
    coverage = result["coverage"]
    assert len(opened) == 2  # Both freshness passes, including nonmatches.
    assert coverage["index_state"] == "current_for_scope"
    assert coverage["validated_roots"] == ["Documentation"]
    assert set(coverage["unvalidated_roots"]) == {"Journal", "Operations", "Codex"}
    assert coverage["requested_root"] == "Documentation"


def test_out_of_scope_edit_is_explicitly_unvalidated_not_globally_current(indexed):
    policy, _, _ = indexed
    (policy.root / "Journal/two.md").write_text("changed outside scope", encoding="utf-8")
    result = search(indexed, "red", root="Documentation")
    assert result["coverage"]["index_state"] == "current_for_scope"
    assert "Journal" in result["coverage"]["unvalidated_roots"]
    assert result["data"]["matches"][0]["path"] == "Documentation/one.md"
    assert code(lambda: search(indexed, "red")) == "index_stale"


def test_unreadable_nonmatch_in_scope_fails_but_other_scopes_are_independent(indexed, monkeypatch):
    policy, _, _ = indexed
    original = index._open_probe
    target = policy.root / "Journal/two.md"
    def denied(path):
        if path == target:
            raise PermissionError("synthetic denial")
        return original(path)
    monkeypatch.setattr(index, "_open_probe", denied)
    assert search(indexed, "absent", root="Documentation")["data"]["matches"] == []
    assert code(lambda: search(indexed, "absent", root="Journal")) == "source_unreadable"
    assert code(lambda: search(indexed, "absent")) == "source_unreadable"


@pytest.mark.parametrize("mutation", ["edit", "add", "remove"])
def test_scoped_changes_still_reject_stale_results(indexed, mutation):
    policy, _, _ = indexed
    path = policy.root / "Documentation/one.md"
    if mutation == "edit":
        path.write_text("changed", encoding="utf-8")
    elif mutation == "add":
        path.with_name("added.md").write_text("new red", encoding="utf-8")
    else:
        path.unlink()
    assert code(lambda: search(indexed, "red", root="Documentation")) == "index_stale"


def test_scoped_search_revalidates_after_query_and_keeps_file_filters(indexed, monkeypatch):
    policy, _, _ = indexed
    assert search(indexed, "red", root="Documentation/one.md")["data"]["matches"][0]["path"] == "Documentation/one.md"
    original = index._inventory
    calls = 0
    def changed(scoped_policy, deadline, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            (policy.root / "Documentation/one.md").write_text("changed", encoding="utf-8")
        return original(scoped_policy, deadline, **kwargs)
    monkeypatch.setattr(index, "_inventory", changed)
    assert code(lambda: search(indexed, "absent", root="Documentation")) == "index_stale"


def test_nested_missing_scope_and_markdown_named_root_keep_policy_boundaries(tmp_path):
    vault = tmp_path / "vault"
    directory = vault / "scope.md"
    directory.mkdir(parents=True)
    (directory / "note.md").write_text("red fixture", encoding="utf-8")
    (vault / "outside.md").write_text("red outside", encoding="utf-8")
    policy = VaultPolicy.from_env(config(vault, NAVIS_MCP_ALLOWED_ROOTS='["scope.md"]'))
    state = str(tmp_path / "state")
    index.rebuild_index(policy, state)
    result = index.search_vault(policy, state, {"query": "red", "root": "SCOPE.MD"})
    assert [m["path"] for m in result["data"]["matches"]] == ["scope.md/note.md"]
    assert result["coverage"]["validated_roots"] == ["scope.md"]
    missing = index.search_vault(policy, state, {"query": "red", "root": "scope.md/missing/leaf"})
    assert missing["data"]["matches"] == []
    assert missing["coverage"]["missing_roots"] == ["scope.md/missing/leaf"]


@pytest.mark.skipif(os.name == "nt", reason="distinct case aliases require a case-sensitive directory")
def test_scoped_search_includes_case_aliases_and_detects_new_alias_files(tmp_path):
    vault = tmp_path / "vault"
    for name in ["Case", "case"]:
        directory = vault / "Documentation" / name
        directory.mkdir(parents=True)
        (directory / "note.md").write_text("red fixture", encoding="utf-8")
    policy = VaultPolicy.from_env(config(vault))
    state = str(tmp_path / "state")
    index.rebuild_index(policy, state)
    assert len(index.search_vault(policy, state, {"query": "red", "root": "Documentation/CASE"})["data"]["matches"]) == 2
    directory = vault / "Documentation" / "CASE"
    directory.mkdir()
    (directory / "new.md").write_text("red new", encoding="utf-8")
    assert code(lambda: index.search_vault(policy, state, {"query": "red", "root": "Documentation/case"})) == "index_stale"


def test_unicode_tokens_and_root_filtering_are_literal(indexed):
    policy, state, _ = indexed
    directory = policy.root / "Documentation" / "Café_100%keep"
    directory.mkdir()
    (directory / "unicode.md").write_text("# Café\n漢字 café literal\n", encoding="utf-8")
    index.rebuild_index(policy, state)
    result = search(indexed, '"漢字 cafe"', root="Documentation/CAFÉ_100%keep")
    assert len(result["data"]["matches"]) == 1
    assert result["data"]["matches"][0]["heading"] == "Café"
    assert result["data"]["matches"][0]["start_line"] == 2


def test_overlapping_roots_do_not_duplicate_notes(indexed):
    policy, state, _ = indexed
    configured = ["Documentation", "Documentation"]
    if os.name == "nt":
        configured.append("documentation")
    policy = VaultPolicy.from_env(config(policy.root, NAVIS_MCP_ALLOWED_ROOTS=json.dumps(configured)))
    assert index.rebuild_index(policy, state)["notes"] == 1
    assert len(index.search_vault(policy, state, {"query": "red"})["data"]["matches"]) == 1


def test_no_matches_and_missing_note_are_distinct(indexed):
    policy, _, _ = indexed
    result = search(indexed, "nonexistent")
    assert result["status"] == "ok" and result["data"]["matches"] == []
    assert not result["truncated"] and result["continuation"] is None
    assert code(lambda: read_note(policy, {"path": "Documentation/missing.md"})) == "not_found"


def test_heading_hashes_and_fences_keep_correct_section_provenance(indexed):
    policy, state, _ = indexed
    path = policy.root / "Documentation" / "one.md"
    path.write_text("# C#\nkeyword one\n~~~\n## Hidden\n~~~not-closing\n## Still hidden\n~~~\n# Tail ###\nkeyword two\n", encoding="utf-8", newline="")
    index.rebuild_index(policy, state)
    result = read_note(policy, {"path": "Documentation/one.md", "section": "C#"})
    assert "keyword one" in result["data"]["content"] and "keyword two" not in result["data"]["content"]
    assert code(lambda: read_note(policy, {"path": "Documentation/one.md", "section": "Still hidden"})) == "section_not_found"
    assert read_note(policy, {"path": "Documentation/one.md", "section": "Tail"})["data"]["content"].endswith("keyword two\n")
    assert search(indexed, '"keyword two"')["data"]["matches"][0]["heading"] == "Tail"


@pytest.mark.parametrize("query", ["", " ", '"unclosed', '""', '"red"blue', "*", "🐱", "x" * 513, "x\ny"])
def test_invalid_queries_do_not_reach_sql(indexed, query):
    assert code(lambda: search(indexed, query)) == "invalid_argument"


@pytest.mark.parametrize("extra", [{"limit": 0}, {"limit": 21}, {"limit": True}, {"limit": "1"},
                                    {"root": "../outside"}, {"root": ""}, {"unexpected": "synthetic"}])
def test_invalid_search_arguments(indexed, extra):
    assert code(lambda: search(indexed, "red", **extra)) == "invalid_argument"


def test_sql_and_fts_operators_are_literal(indexed):
    policy, state, _ = indexed
    (policy.root / "Documentation" / "operator.md").write_text("red OR blue AND content", encoding="utf-8")
    index.rebuild_index(policy, state)
    assert [m["path"] for m in search(indexed, "red OR blue")["data"]["matches"]] == ["Documentation/operator.md"]
    assert search(indexed, "red NOT blue")["data"]["matches"] == []
    assert search(indexed, "x;DROP_TABLE")["data"]["matches"] == []
    assert len(search(indexed, "red")["data"]["matches"]) == 3


@pytest.mark.parametrize("mutation", ["changed", "removed", "added", "renamed", "touched", "new_root"])
def test_stale_inventory_never_returns_results_and_rebuild_recovers(indexed, mutation):
    policy, state, _ = indexed
    path = policy.root / "Documentation" / "one.md"
    if mutation == "changed":
        path.write_text("replacement red", encoding="utf-8")
    elif mutation == "removed":
        path.unlink()
    elif mutation == "added":
        (policy.root / "Documentation" / "added.md").write_text("red", encoding="utf-8")
    elif mutation == "renamed":
        path.rename(path.with_name("renamed.md"))
    elif mutation == "touched":
        info = path.stat()
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1000000000))
    else:
        (policy.root / "Operations").mkdir()
    assert code(lambda: search(indexed, "red")) == "index_stale"
    assert read_note(policy, {"path": "Journal/two.md"})["status"] == "ok"
    index.rebuild_index(policy, state)
    assert search(indexed, "red")["coverage"]["index_state"] == "current"


def test_missing_root_transition_and_policy_fingerprint(indexed):
    policy, state, _ = indexed
    (policy.root / "Journal" / "two.md").unlink()
    (policy.root / "Journal").rmdir()
    assert code(lambda: search(indexed, "no-match")) == "index_stale"
    index.rebuild_index(policy, state)
    assert "Journal" in search(indexed, "red")["coverage"]["missing_roots"]
    narrowed = VaultPolicy.from_env(config(policy.root, NAVIS_MCP_ALLOWED_ROOTS='["Journal"]'))
    assert code(lambda: index.search_vault(narrowed, state, {"query": "red"})) == "index_stale"


def test_unreadable_nonmatching_source_is_not_no_matches_and_failed_build_retains_generation(indexed, monkeypatch):
    policy, state, _ = indexed
    target = policy.root / "Journal" / "two.md"
    old = (Path(state) / "vault-index.db").read_bytes()
    original = index._open_probe

    def denied(path):
        if path == target:
            raise PermissionError("SYNTHETIC_PRIVATE_ERROR")
        return original(path)

    monkeypatch.setattr(index, "_open_probe", denied)
    assert code(lambda: search(indexed, "absent")) == "source_unreadable"
    assert code(lambda: index.rebuild_index(policy, state)) == "source_unreadable"
    assert (Path(state) / "vault-index.db").read_bytes() == old
    assert not list(Path(state).glob("*.tmp"))


@pytest.mark.parametrize("contents,error", [(b"\xff", "unsupported_encoding"), (b"x" * (1024 * 1024 + 1), "file_too_large")], ids=["invalid-utf8", "oversized"])
def test_failed_rebuild_keeps_old_database_and_removes_temporary_files(indexed, contents, error):
    policy, state, _ = indexed
    old = (Path(state) / "vault-index.db").read_bytes()
    (policy.root / "Journal" / "invalid.md").write_bytes(contents)
    assert code(lambda: index.rebuild_index(policy, state)) == error
    assert (Path(state) / "vault-index.db").read_bytes() == old
    assert [p.name for p in Path(state).iterdir()] == ["vault-index.db"]


def test_missing_corrupt_and_incompatible_index(indexed):
    policy, state, _ = indexed
    target = Path(state) / "vault-index.db"
    assert code(lambda: index.search_vault(policy, None, {"query": "red"})) == "index_unavailable"
    target.unlink()
    assert code(lambda: search(indexed, "red")) == "index_unavailable"
    assert not target.exists()  # Read-only SQLite must not create an empty file.
    target.write_bytes(b"not sqlite")
    assert code(lambda: search(indexed, "red")) == "index_unavailable"
    index.rebuild_index(policy, state)
    with sqlite3.connect(target) as db:
        db.execute("UPDATE metadata SET value=?", (json.dumps({"schema": 999}),))
    assert code(lambda: search(indexed, "red")) == "index_unavailable"
    assert read_note(policy, {"path": "Journal/two.md"})["status"] == "ok"


def test_incomplete_index_is_not_a_successful_empty_search(indexed):
    _, state, _ = indexed
    with sqlite3.connect(Path(state) / "vault-index.db") as db:
        db.execute("DELETE FROM notes")
    assert code(lambda: search(indexed, "red")) == "index_unavailable"


def test_vault_unavailable_takes_precedence(indexed):
    policy, _, _ = indexed
    moved = policy.root.with_name("temporarily-unavailable")
    policy.root.rename(moved)
    try:
        assert code(lambda: search(indexed, "red")) == "vault_unavailable"
        assert code(lambda: index.search_vault(policy, None, {"query": "red"})) == "vault_unavailable"
    finally:
        moved.rename(policy.root)


def test_excluded_paths_and_real_junctions_never_enter_index(indexed, tmp_path):
    policy, state, _ = indexed
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "leak.md").write_text("LEAKMARKER", encoding="utf-8")
    base = policy.root / "Documentation"
    for name in (".hidden", "excluded", "credentials"):
        (base / name).mkdir()
        (base / name / "leak.md").write_text("LEAKMARKER", encoding="utf-8")
    (base / "settings.md").write_text("LEAKMARKER", encoding="utf-8")
    (base / "tokens.md").write_text("LEAKMARKER", encoding="utf-8")
    link = base / "alias"
    _link(link, outside)
    try:
        policy = VaultPolicy.from_env(config(policy.root, NAVIS_MCP_DENIED_PATHS='["Documentation/excluded"]'))
        index.rebuild_index(policy, state)
        assert code(lambda: read_note(policy, {"path": "Documentation/credentials/leak.md"})) == "not_found"
        assert code(lambda: read_note(policy, {"path": "Documentation/tokens.md"})) == "not_found"
        assert index.search_vault(policy, state, {"query": "LEAKMARKER"})["data"]["matches"] == []
        with sqlite3.connect(Path(state) / "vault-index.db") as db:
            assert db.execute("SELECT count(*) FROM notes WHERE notes MATCH 'LEAKMARKER'").fetchone()[0] == 0
    finally:
        link.unlink() if link.is_symlink() else link.rmdir()


def test_same_metadata_modified_hit_is_rechecked_by_digest(indexed):
    policy, _, _ = indexed
    path = policy.root / "Documentation" / "one.md"
    info = path.stat()
    path.write_bytes(path.read_bytes().replace(b"orchard", b"changed"))
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert code(lambda: search(indexed, "red")) == "index_stale"


def test_output_budget_and_unicode_snippets_are_bounded(indexed):
    from navis_vault_mcp import _result
    policy, state, _ = indexed
    for n in range(24):
        (policy.root / "Documentation" / f"unicode{n}.md").write_text("needle " + "漢" * 800, encoding="utf-8")
    index.rebuild_index(policy, state)
    result = search(indexed, "needle", limit=20)
    assert result["truncated"] and 0 < len(result["data"]["matches"]) <= 20
    assert all(len(m["snippet"]) <= 500 for m in result["data"]["matches"])
    assert len(_result(result).model_dump_json(by_alias=True).encode("utf-8")) < 64 * 1024


def test_state_cannot_live_inside_vault_or_checkout_and_links_are_denied(indexed, tmp_path):
    policy, state, _ = indexed
    for invalid in (policy.root / "private-state", index.CHECKOUT / ".tools" / "mcp-state"):
        assert code(lambda: index.rebuild_index(policy, str(invalid))) == "invalid_configuration"
        assert not invalid.exists()
    alias = tmp_path / "alias-state"
    _link(alias, Path(state))
    try:
        assert code(lambda: index.search_vault(policy, str(alias), {"query": "red"})) == "index_unavailable"
    finally:
        alias.unlink() if alias.is_symlink() else alias.rmdir()


def test_inventory_and_deadline_limits_do_not_replace_generation(indexed, monkeypatch):
    policy, state, _ = indexed
    old = (Path(state) / "vault-index.db").read_bytes()
    monkeypatch.setattr(index, "MAX_NOTES", 1)
    assert code(lambda: index.rebuild_index(policy, state)) == "inventory_limit_exceeded"
    assert (Path(state) / "vault-index.db").read_bytes() == old
    assert code(lambda: index.rebuild_index(policy, state, deadline=time.monotonic() - 1)) == "deadline_exceeded"


def test_search_revalidates_after_query_even_without_matches(indexed, monkeypatch):
    original = index._inventory
    calls = 0

    def changing(policy, deadline, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            (policy.root / "Journal" / "two.md").write_text("changed content", encoding="utf-8")
        return original(policy, deadline, **kwargs)

    monkeypatch.setattr(index, "_inventory", changing)
    assert code(lambda: search(indexed, "no-match")) == "index_stale"


def test_inventory_parallelizes_every_readability_probe_with_bounded_work(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    directory = vault / "Documentation"
    directory.mkdir(parents=True)
    for i in range(12):
        (directory / f"note-{i}.md").write_text("fixture", encoding="utf-8")
    policy = VaultPolicy.from_env(config(vault, NAVIS_MCP_ALLOWED_ROOTS='["Documentation"]'))
    monkeypatch.setattr(index, "IO_WORKERS", 4)
    original = index._open_probe
    barrier, lock = threading.Barrier(4), threading.Lock()
    active = peak = opened = 0

    @contextmanager
    def observed(path):
        nonlocal active, peak, opened
        with original(path) as stream:
            if path.parent == directory:
                with lock:
                    active += 1
                    opened += 1
                    peak = max(peak, active)
                try:
                    barrier.wait(timeout=5)
                    yield stream
                finally:
                    with lock:
                        active -= 1
            else:
                yield stream

    monkeypatch.setattr(index, "_open_probe", observed)
    files, _ = index._inventory(policy, time.monotonic() + 10)
    assert len(files) == opened == 12 and peak == 4
    assert all(metadata == index._metadata((vault / relative).lstat()) for relative, metadata in files.items())


def test_directory_replaced_during_probe_cannot_publish_a_generation(indexed, monkeypatch):
    policy, state, _ = indexed
    old = (Path(state) / "vault-index.db").read_bytes()
    directory = policy.root / "Documentation"
    replacement = policy.root / "replacement"
    replacement.mkdir()
    (replacement / "one.md").write_bytes((directory / "one.md").read_bytes())
    original = index._probe_file
    changed = False

    def replace_directory(item):
        nonlocal changed
        result = original(item)
        if item[0] == "Documentation/one.md" and not changed:
            changed = True
            directory.rename(policy.root / "old-documents")
            replacement.rename(directory)
        return result

    monkeypatch.setattr(index, "_probe_file", replace_directory)
    assert code(lambda: index.rebuild_index(policy, state)) == "source_changed"
    assert (Path(state) / "vault-index.db").read_bytes() == old


def test_file_replaced_after_readability_open_is_detected(indexed, monkeypatch):
    policy, _, _ = indexed
    target = policy.root / "Documentation/one.md"
    original = index._open_probe

    @contextmanager
    def replace_after_open(path):
        with original(path) as stream:
            yield stream
        if path == target:
            target.rename(target.with_suffix(".old"))
            target.write_bytes(b"new fixture")

    monkeypatch.setattr(index, "_open_probe", replace_after_open)
    assert code(lambda: index._inventory(policy, time.monotonic() + 10)) == "source_changed"


def test_inflight_inventory_deadline_fails_without_caching_a_partial_result(indexed, monkeypatch):
    policy, _, _ = indexed
    original = index._probe_file

    def slow(item):
        time.sleep(0.04)
        return original(item)

    with monkeypatch.context() as patch:
        patch.setattr(index, "_probe_file", slow)
        assert code(lambda: index._inventory(policy, time.monotonic() + 0.01)) == "deadline_exceeded"
    assert len(index._inventory(policy, time.monotonic() + 10)[0]) == 2


def test_cli_and_real_stdio_search_do_not_mutate_vault_or_index(indexed):
    policy, state, _ = indexed
    env = {**os.environ, **config(policy.root), "NAVIS_MCP_STATE_DIR": state}
    before = {p.relative_to(policy.root): p.read_bytes() for p in policy.root.rglob("*") if p.is_file()}
    cli = subprocess.run([sys.executable, str(Path(__file__).parents[1] / "navis_vault_index.py"), "rebuild"],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=15)
    assert cli.returncode == 0 and json.loads(cli.stdout)["notes"] == 2 and cli.stderr == ""
    db_before = (Path(state) / "vault-index.db").read_bytes()
    wire = Wire(env)
    try:
        wire.start()
        tool = next(t for t in wire.call("tools/list")["result"]["tools"] if t["name"] == "search_vault")
        assert tool["annotations"]["readOnlyHint"] and tool["inputSchema"]["additionalProperties"] is False
        found = wire.call("tools/call", {"name": "search_vault", "arguments": {"query": '"red blue"'}})["result"]
        assert not found["isError"] and len(found["structuredContent"]["data"]["matches"]) == 1
        unknown = wire.call("tools/call", {"name": "rebuild_index", "arguments": {}})["result"]
        assert unknown["isError"] and unknown["structuredContent"]["error"]["code"] == "unknown_tool"
        assert (Path(state) / "vault-index.db").read_bytes() == db_before
        assert {p.relative_to(policy.root): p.read_bytes() for p in policy.root.rglob("*") if p.is_file()} == before
        (policy.root / "Journal" / "two.md").write_text("changed", encoding="utf-8")
        stale = wire.call("tools/call", {"name": "search_vault", "arguments": {"query": "red"}})["result"]
        assert stale["isError"] and stale["structuredContent"]["error"]["code"] == "index_stale"
        assert "matches" not in json.dumps(stale)
    finally:
        logs = wire.close()
        assert wire.proc.returncode == 0 and logs == ""


def test_search_profile_preserves_results_and_checks(indexed):
    from scripts.profile_vault_search import profile

    policy, state, _ = indexed
    original = index._inventory
    result, report = profile(policy, state, {"query": "orchard"}, 10)
    assert index._inventory is original
    assert result == search(indexed, "orchard")
    assert len(report["inventory_ms"]) == 2
    assert {"walk", "probe_wait", "lookup", "hit_validation", "excerpts"} <= report["ms"].keys()
    assert "orchard" not in json.dumps(report) and "one.md" not in json.dumps(report)
    (policy.root / "Documentation/one.md").unlink()
    assert code(lambda: profile(policy, state, {"query": "orchard"}, 10)) == "index_stale"
    assert index._inventory is original


def test_child_filter_matches_full_path_rules(tmp_path):
    from services.vault_access import _parts, _path_input

    policy = VaultPolicy.from_env(config(tmp_path, NAVIS_MCP_ALLOWED_ROOTS='["Library"]',
                                         NAVIS_MCP_DENIED_PATHS='["Library/Hidden","Library/100%/Denied.md"]'))
    for parent in [("Library",), ("Library", "100%"), ("Library", "Ångström"), ("Library", "x" * 1000)]:
        accepts = policy.child_filter(parent)
        for name in ["ordinary.md", "Hidden", "DENIED.md", "%2f.md", "a%b.md", "秘密.md",
                     "secret.txt", ".token", "file.bak", "a.backup.md", "bad\\child", "a/b",
                     " x.md", "NUL.md", "x.", "x" * 14, "x" * 15, "%" * 5, "file:stream"]:
            path = parent + (name,)
            try:
                expected = _parts(_path_input("/".join(path))) == path and policy.allows(path)
            except VaultAccessError:
                expected = False
            assert accepts(name) == expected, (parent, name)
    for blocked in [("Library", "hidden"), ("Library", "settings"), ("Journal",)]:
        assert code(lambda: policy.child_filter(blocked)) == "not_found"


def test_second_pass_rechecks_nonmatch_after_lookup(indexed, monkeypatch):
    policy, _, _ = indexed
    target = policy.root / "Journal/two.md"
    original = index._open_probe
    checks = []

    def revoke(path):
        if path == target:
            checks.append(path)
            if len(checks) == 2:
                raise PermissionError
        return original(path)

    monkeypatch.setattr(index, "_open_probe", revoke)
    assert code(lambda: search(indexed, "orchard")) == "source_unreadable"
    assert len(checks) == 2


def test_name_reuse_still_checks_parent_denies_and_length(tmp_path):
    policy = VaultPolicy.from_env(config(tmp_path, NAVIS_MCP_ALLOWED_ROOTS='["Library"]',
                                         NAVIS_MCP_DENIED_PATHS='["Library/Other/Denied.md"]'))
    names = set()
    accepts = policy.child_filter(("Library",), valid_names=names)
    assert accepts("Denied.md") and accepts("long-component-name.md")
    assert not accepts("bad/name") and not accepts(".hidden")
    assert names == {"Denied.md", "long-component-name.md"}
    assert not policy.child_filter(("Library", "Other"), valid_names=names)("Denied.md")
    assert not policy.child_filter(("Library", "x" * 1000), valid_names=names)("long-component-name.md")


def test_batched_nonmatch_revocation_after_success(indexed, monkeypatch):
    policy, state, _ = indexed
    folder = policy.root / "Journal"
    for n in range(67):
        (folder / f"extra-{n}.md").write_text("unrelated", encoding="utf-8")
    index.rebuild_index(policy, state)
    original = index._open_probe
    target = folder / "extra-61.md"
    calls = []

    def revoke(path):
        if path == target:
            calls.append(path)
            if len(calls) == 4:
                raise PermissionError
        return original(path)

    monkeypatch.setattr(index, "_open_probe", revoke)
    assert search(indexed, "orchard")["data"]["matches"]
    assert code(lambda: search(indexed, "orchard")) == "source_unreadable"
    assert len(calls) == 4


def test_batch_preserves_order_and_partial_tail(monkeypatch):
    monkeypatch.setattr(index, "_probe_file", lambda item: item)
    items = list(range(263))
    assert list(index._probe_batches(iter(items), len(items), time.monotonic() + 5)) == items


def test_search_batches_never_queue_rebuild_snapshots(indexed, monkeypatch):
    policy, state, _ = indexed
    original = index._probe_batches
    calls = []

    def observe(work, count, deadline):
        calls.append(count)
        for item in original(work, count, deadline):
            assert len(item) == 2
            yield item

    monkeypatch.setattr(index, "_probe_batches", observe)
    index.rebuild_index(policy, state)
    assert not calls
    search(indexed, "orchard")
    assert calls == [2, 2]
