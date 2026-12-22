"""Disposable graph, adapter and authorization tests. Never read a personal Vault."""
import ast
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from services import knowledge_map as km
from services.vault_access import VaultPolicy
from services.vault_index import rebuild_index

BACKEND = Path(__file__).resolve().parents[1]
DAY = "Journal/2026/12/2026-12-12.md"
GUIDE = "Library/Reading/Rest Guide.md"
TRIP = "Library/Travel/Rail travel.md"
FARE = "Library/Travel/Fares.md"
BRIDGE = "Library/Notes/Night train.md"
ALONE = "Library/Craft/Pottery.md"
DENIED = "Library/hidden/canary.md"
URL = "/api/knowledge-notes/map"


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def rebuild(root):
    env = km.settings(Path.home() / km.CONFIG)
    assert Path(env["NAVIS_ROOT"]) == root
    rebuild_index(VaultPolicy.from_env(env), env["NAVIS_MCP_STATE_DIR"])


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    for name, text in {
        DAY: "Nightly stroll for better sleep. #area/self",
        GUIDE: "Evening walk to improve rest. Relaxation practices.",
        TRIP: "Rail travel and ticket prices. Train timetable. #area/world",
        FARE: "Train timetable and ticket prices. Rail travel. #area/finance",
        BRIDGE: "Evening rest and relaxation. Train ticket prices. #area/world\n[[Reading]]\n## Selected source references\n[[Library/Reading/Rest Guide|Sleep]]",
        ALONE: "Glazing clay ceramics\n~~~\n[[Rest Guide]]\n~~~",
        DENIED: "secretcanary clay ceramics [[Pottery]]",
        "Operations/other.md": "secretcanary clay ceramics",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")
    env = {"NAVIS_ROOT": str(root), "NAVIS_MCP_TIMEZONE": "UTC",
           "NAVIS_MCP_ALLOWED_ROOTS": '["Journal","Library","Operations"]',
           "NAVIS_MCP_DENIED_PATHS": '["Library/hidden"]',
           "NAVIS_MCP_STATE_DIR": str(tmp_path / "state")}
    home = tmp_path / "home"
    config = home / km.CONFIG
    config.parent.mkdir(parents=True)
    config.write_text('[mcp_servers.navis_vault_readonly]\nenabled_tools=["search_vault"]\nargs='
                      + json.dumps([str(BACKEND / "navis_vault_mcp.py")])
                      + '\n[mcp_servers.navis_vault_readonly.env]\n'
                      + ''.join(f'{k}={json.dumps(v)}\n' for k, v in env.items()), encoding="utf8")
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    rebuild(root)
    return root


def build(root):
    return km.knowledge_map(root, {"action": "map"})


def read(root, data, path):
    return km.knowledge_map(root, {"action": "read", "generation": data["generation"], "path": path})


def trends(root):
    return km.knowledge_map(root, {"action": "trends"})


def test_trends_local_dates_terms_and_coverage(vault):
    from datetime import datetime, timezone
    for path, content in {
        "Journal/2025-12-31.md": "Sleep sleep sleeping\n# Heading\n[[Canary]]\n<!-- hidden -->\n#area/self",
        "Journal/2026-01-01.md": "Rest and budget\n# Heading\n[[Canary]]\n<!-- hidden -->\n#area/self",
        "Journal/2026-02-30.md": "budget",
        "Journal/undated.md": "budget",
        "Library/unfinished.md": "~~~",
    }.items():
        (vault / path).write_text(content, encoding="utf8")
    stamp = datetime(2026, 1, 1, 0, 15, tzinfo=timezone.utc).timestamp()
    os.utime(vault / GUIDE, (stamp, stamp))
    rebuild(vault)
    before = snapshot(vault)
    report = trends(vault)
    assert report["state"] == "ready"
    assert report["skipped"] == {"journal": 2, "library": 1}
    rows = {n["path"]: n for n in report["nodes"]}
    assert set(rows) == {DAY, GUIDE, TRIP, FARE, BRIDGE, ALONE, "Journal/2025-12-31.md", "Journal/2026-01-01.md"}
    for day in ("2025-12-31", "2026-01-01"):
        row = rows[f"Journal/{day}.md"]
        assert row["date"] == day and row["topics"] == ["sleep"] and row["tags"] == ["#area/self"]
    assert rows[GUIDE]["date"] == "2026-01-01" and rows[GUIDE]["folder"] == "library"
    assert "canary" not in str(report).lower() and "Operations" not in str(report)
    assert read(vault, report, DAY)["text"] == before[DAY].decode()
    assert snapshot(vault) == before


def health(root):
    return km.knowledge_map(root, {"action": "health"})


def test_incremental_features_reuse_and_removal(vault, monkeypatch):
    import sqlite3
    from scripts import refresh_vault_index as worker

    db_path = vault.parent / "state/vault-index.db"
    config = Path.home() / km.CONFIG
    original = km.index._extract_features
    calls = []

    def trace(text):
        calls.append(len(text))
        return original(text)

    monkeypatch.setattr(km.index, "_extract_features", trace)
    before = snapshot(vault)
    cold = [view(vault) for view in (build, health, trends)]
    assert worker.refresh(config) == "unchanged"
    rebuild(vault)
    assert not calls and before == snapshot(vault)
    with monkeypatch.context() as patch:
        patch.setattr(km, "features", lambda *a, **kw: pytest.fail("Unexpected parsing"))
        warm = [view(vault) for view in (build, health, trends)]
    for a, b in zip(cold, warm):
        assert a["state"] == b["state"] == "ready"
        for key in ("generation", "indexedAt"):
            a.pop(key)
            b.pop(key)
        assert a == b

    (vault / GUIDE).write_text("Updated article on exercise habits.")
    assert worker.refresh(config) == "refreshed"
    assert calls == [len("Updated article on exercise habits.")]
    calls.clear()
    (vault / GUIDE).rename(vault / "Library/New.md")
    (vault / ALONE).unlink()
    assert worker.refresh(config) == "refreshed"
    assert len(calls) == 1
    with closing(sqlite3.connect(db_path)) as db:
        paths = {p for p, in db.execute("SELECT path FROM knowledge")}
    assert paths == {DAY, BRIDGE, TRIP, FARE, "Library/New.md"}


@pytest.mark.parametrize("damage", ["old", "previous_version", "corrupt", "missing"])
def test_feature_fallback_and_repair(vault, monkeypatch, damage):
    import sqlite3
    from scripts import refresh_vault_index as worker

    db_path = vault.parent / "state/vault-index.db"
    report = build(vault)
    with closing(sqlite3.connect(db_path)) as db, db:
        if damage == "old":
            meta = json.loads(db.execute("SELECT value FROM metadata").fetchone()[0])
            del meta["features"]
            db.execute("UPDATE metadata SET value=?", (json.dumps(meta),))
            db.execute("DROP TABLE knowledge")
        elif damage == "previous_version":
            meta = json.loads(db.execute("SELECT value FROM metadata").fetchone()[0])
            meta["features"] = 2
            db.execute("UPDATE metadata SET value=?", (json.dumps(meta),))
            db.execute("UPDATE knowledge SET payload='broken'")
        elif damage == "corrupt":
            db.execute("UPDATE knowledge SET payload='broken' WHERE path=?", (DAY,))
        else:
            db.execute("DELETE FROM knowledge WHERE path=?", (DAY,))
    before = db_path.read_bytes()
    assert build(vault) == report and db_path.read_bytes() == before
    assert worker.refresh(Path.home() / km.CONFIG) == "refreshed"
    monkeypatch.setattr(km, "features", lambda *a, **kw: pytest.fail("Unexpected parsing"))
    assert build(vault)["nodes"] == report["nodes"]


def test_failed_derivation_keeps_previous_generation(vault, monkeypatch):
    db_path = vault.parent / "state/vault-index.db"
    before = db_path.read_bytes()
    (vault / GUIDE).write_text("new text")

    def fail(_):
        raise OSError("test")

    monkeypatch.setattr(km.index, "_extract_features", fail)
    with pytest.raises(km.VaultAccessError):
        rebuild(vault)
    assert db_path.read_bytes() == before and not list(db_path.parent.glob("*.tmp"))
    assert build(vault) == {"state": "stale"}


def test_capture_rejects_directory_swap_and_discards_partial_data(vault, monkeypatch):
    policy = VaultPolicy.from_env(km.settings(Path.home() / km.CONFIG))
    probe = km.index._probe_file
    captured = {}

    def swap(item):
        result = probe(item)
        if item[0] == GUIDE:
            folder = (vault / GUIDE).parent
            folder.rename(vault / "moved")
            folder.mkdir()
        return result

    monkeypatch.setattr(km.index, "_probe_file", swap)
    with pytest.raises(km.VaultAccessError):
        km.index._inventory(policy, time.monotonic() + 5, capture=captured)
    assert not captured


def test_health_findings(vault):
    copy = "Library/Rest Guide.md"
    (vault / copy).write_bytes((vault / GUIDE).read_bytes())
    (vault / DENIED).write_bytes((vault / GUIDE).read_bytes())
    (vault / BRIDGE).write_text("[[Rest Guide]]\n[[Library/hidden/canary]]\n[[Fares.MD|ok]]\n"
                                "[[Library/Reading/Rest Guide#section]]\n`[[example]]`\n[[Rest Guide]]")
    (vault / "Library/unfinished.md").write_text("~~~\n[[example]]")
    rebuild(vault)
    before = snapshot(vault)
    report = health(vault)
    paths = [n["path"] for n in report["nodes"]]
    assert len(paths) == 8 and "canary" not in str(report)
    assert report["duplicates"] == [sorted([paths.index(GUIDE), paths.index(copy)])]
    assert {paths[i] for i in report["untagged"]} == {GUIDE, copy, BRIDGE, ALONE}
    assert report["isolated"] == [paths.index(ALONE)]
    assert report["skipped"] == [paths.index("Library/unfinished.md")]
    assert sorted(report["links"], key=lambda row: row["line"]) == [
        {"source": paths.index(BRIDGE), "line": 1, "ambiguous": True},
        {"source": paths.index(BRIDGE), "line": 2, "ambiguous": False}]
    assert read(vault, report, GUIDE)["state"] == "opened"
    assert snapshot(vault) == before


def test_health_moved_target(vault):
    old = health(vault)
    assert len(old["links"]) == 1
    (vault / GUIDE).rename(vault / "Library/Moved.md")
    assert health(vault) == {"state": "stale"}
    rebuild(vault)
    new = health(vault)
    assert GUIDE not in str(new) and len(new["links"]) == 2
    assert read(vault, old, GUIDE)["state"] == "stale"


def test_topics_explicit_inferred_isolated_and_reads(vault):
    before = snapshot(vault)
    data = build(vault)
    assert data["state"] == "ready"
    paths = {n["path"]: i for i, n in enumerate(data["nodes"])}
    assert set(paths) == {DAY, GUIDE, TRIP, FARE, BRIDGE, ALONE}
    assert "canary" not in str(data) and "Operations" not in str(data)
    assert data["nodes"][paths[DAY]]["date"] == "2026-12-12"
    assert data["nodes"][paths[BRIDGE]]["tags"] == ["#area/world"]
    assert data["nodes"][paths[GUIDE]]["tags"] == []
    assert data["nodes"][paths[DAY]]["group"] != data["nodes"][paths[TRIP]]["group"]
    assert len(data["clusters"]) >= 2
    edges = {frozenset((e["a"], e["b"])): e for e in data["edges"]}
    assert all(paths[ALONE] not in edge for edge in edges)
    inferred = edges[frozenset((paths[GUIDE], paths[DAY]))]
    assert not inferred["linkedFrom"] and "sleep" in inferred["topics"]
    assert edges[frozenset((paths[BRIDGE], paths[GUIDE]))]["linkedFrom"] == [paths[BRIDGE]]
    assert frozenset((paths[TRIP], paths[BRIDGE])) in edges
    for path in paths:
        assert read(vault, data, path) == {"state": "opened", "text": before[path].decode()}
    for path in [DENIED, "Operations/other.md", "Library/../Operations/other.md"]:
        assert "text" not in read(vault, data, path)
    assert snapshot(vault) == before and build(vault) == data


@pytest.mark.parametrize("event", ["removed", "excluded", "same_size"])
def test_stale_refresh_drops_old_data(vault, event):
    old = build(vault)
    path = vault / BRIDGE
    if event == "excluded":
        config = Path.home() / km.CONFIG
        config.write_text(config.read_text().replace(json.dumps('["Library/hidden"]'),
                                                     json.dumps('["Library/hidden","Library/Notes"]')))
        assert not VaultPolicy.from_env(km.settings(config)).allows(BRIDGE.split("/"))
    elif event == "removed":
        path.unlink()
    else:
        info = path.stat()
        path.write_bytes(b"x" * info.st_size)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert trends(vault) == health(vault) == build(vault) == {"state": "stale"}
    assert "text" not in read(vault, old, BRIDGE)
    rebuild(vault)
    result = build(vault)
    assert result["state"] == "ready" and result["generation"] != old["generation"]
    assert "text" not in read(vault, old, GUIDE)
    if event != "same_size":
        assert BRIDGE not in str(result) and BRIDGE not in str(health(vault)) and BRIDGE not in str(trends(vault))
    assert all(not edge["linkedFrom"] for edge in result["edges"])


def test_sparse_unavailable_and_mismatched_root(vault):
    for path in vault.rglob("*.md"):
        if path != vault / ALONE:
            path.unlink()
    rebuild(vault)
    result = build(vault)
    assert result["state"] == "ready" and len(result["nodes"]) == 1 and not result["edges"]
    assert build(vault.parent) == {"state": "unavailable"}
    (vault.parent / "state/vault-index.db").unlink()
    assert trends(vault) == health(vault) == build(vault) == {"state": "unavailable"}


def test_ambiguous_and_reciprocal_links():
    paths = ["Library/A/Book.md", "Library/B/Book.md", "Journal/entry.md"]
    nodes = [{"path": p} for p in paths]
    graph = km.graph(nodes, [[], [], []], [["journal/entry"], [], ["book", "library/a/book"]], time.monotonic()+5)
    assert graph["edges"] == [{"a": 0, "b": 2, "linkedFrom": [0, 2], "topics": []}]


@pytest.mark.parametrize("action", ["map", "health", "trends"])
def test_packaged_adapter(vault, action):
    package = vault.parent / "bundle"
    config = BACKEND.parent / "frontend/src-tauri/tauri.conf.json"
    for src, dst in json.loads(config.read_text(encoding="utf8"))["bundle"]["resources"].items():
        if dst.startswith("backend/services/") or dst == "backend/native_knowledge_notes.py":
            target = package / dst
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((config.parent / src).read_bytes())
    response = subprocess.run([sys.executable, str(package / "backend/native_knowledge_notes.py")],
                              input=json.dumps({"path": URL, "body": {"action": action}}),
                              text=True, capture_output=True, cwd=package, check=True,
                              env={**os.environ, "NAVIS_ROOT": str(vault)})
    assert json.loads(response.stdout)["body"] == km.knowledge_map(vault, {"action": action})


def test_loopback_only(vault):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.testclient import TestClient
    app = FastAPI()
    tree = ast.parse((BACKEND / "main.py").read_text(encoding="utf8"))
    route = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "get_knowledge_map")
    scope = {"app": app, "HTTPException": HTTPException, "NAVIS_ROOT": str(vault), "Request": Request}
    exec(compile(ast.Module(body=[route], type_ignores=[]), "main.py", "exec"), scope)
    with TestClient(app, client=("127.0.0.1", 50000)) as local:
        assert local.post(URL, json={"action": "map"}).json() == build(vault)
    with TestClient(app, client=("192.0.2.1", 50000)) as remote:
        assert remote.post(URL, json={"action": "map"}).status_code == 403


def test_library_dates_preserve_entry_dates_and_survive_bulk_edits(vault):
    from datetime import datetime, timezone
    config = Path.home() / km.CONFIG
    config.write_text(config.read_text().replace("UTC", "America/Chicago"))
    (vault / GUIDE).write_text("---\ncreated: 2021-01-01T01:30:00Z\nacquired: 2020-02-29\n"
                              "published: March 3, 2019\n---\n*Transmuted from PDF on 2023-04-05.*\nSleep")
    (vault / TRIP).write_text("Created:\n2/19/2022 12:30\nPublished: 2018\nTrain")
    (vault / DAY).write_text("Created: 2003-09-08\nSleep")
    (vault / DENIED).write_text("Created: 1902-03-04")
    for path in (GUIDE, TRIP, DAY):
        stamp = datetime(2026, 3, 1, 2, tzinfo=timezone.utc).timestamp()
        os.utime(vault / path, (stamp, stamp))
    rebuild(vault)
    before = snapshot(vault)
    report = trends(vault)
    assert snapshot(vault) == before and report["timezone"] == "America/Chicago"
    assert "1902-03-04" not in str(report)
    rows = {n["path"]: n for n in report["nodes"]}
    assert rows[DAY]["date"] == "2026-12-12" and "dates" not in rows[DAY]
    assert rows[GUIDE]["date"] == rows[TRIP]["date"] == "2026-02-28"
    dates = rows[GUIDE]["dates"]
    assert dates["created"] == [{"field": "created", "line": 2, "date": "2020-12-31"}]
    assert dates["acquired"][0]["date"] == "2020-02-29"
    assert dates["published"][0]["date"] == "2019-03-03"
    assert dates["converted"][0]["date"] == "2023-04-05"
    assert rows[TRIP]["dates"]["created"][0]["date"] == "2022-02-19"
    assert rows[TRIP]["dates"]["published"][0]["date"] == "2018"
    (vault / GUIDE).write_text((vault / GUIDE).read_text() + "\nAnother edit")
    assert trends(vault)["state"] == "stale"
    stamp = datetime(2026, 8, 1, 12, tzinfo=timezone.utc).timestamp()
    os.utime(vault / GUIDE, (stamp, stamp))
    rebuild(vault)
    edited = next(n for n in trends(vault)["nodes"] if n["path"] == GUIDE)
    assert edited["date"] == "2026-08-01" and edited["dates"] == dates


def test_date_evidence_keeps_alternatives_and_rejects_unrelated_dates():
    from zoneinfo import ZoneInfo
    dates = km.library_dates(
        "Created: 2/3/2020\nCreation date: 2021-01-02\nPublished: 2021-02-29\n"
        "Date: 1999-01-01\nI bought a book on 1999-01-01\n~~~\nAcquired: 1999-01-01\n~~~\n"
        "<!--\nAcquired: 1999-01-01\n-->\n**Published:** 31 Jan 2010", ZoneInfo("UTC"))
    assert dates["created"][0] == {"field": "created", "line": 1, "mdy": "2020-02-03", "dmy": "2020-03-02"}
    assert dates["created"][1]["date"] == "2021-01-02"
    assert dates["published"][0] == {"field": "published", "line": 3}
    assert dates["published"][1]["date"] == "2010-01-31"
    assert "acquired" not in dates and "1999" not in str(dates)


def test_link_classification(vault):
    (vault / BRIDGE).write_text("[[../Reading/Rest%20Guide#Title|Read]]\n![[scan.pdf]]\n"
                                "[[../../private-canary]]\n[[#Local]]")
    rebuild(vault)
    report = health(vault)
    assert "private-canary" not in str(report) and "scan.pdf" not in str(report)
    assert all(report["linkKinds"][k] for k in ("relative", "encoded", "anchor", "alias", "resolved"))
    source = next(i for i, n in enumerate(report["nodes"]) if n["path"] == BRIDGE)
    assert [(r["line"], r["kind"]) for r in report["links"] if r["source"] == source] == [
        (2, "attachment"), (3, "unsupported")]


def test_sparse_title_evidence_and_health_agree(vault):
    left = "Library/Orchard irrigation pumps basics.md"
    right = "Library/Orchard irrigation pumps maintenance.md"
    for path, body in [(left, "delta"), (right, "gamma"),
                       (str(Path(DENIED).with_name("Orchard irrigation pumps canary.md")), "secret"),
                       ("Library/Orchard irrigation pumps malformed.md", "~~~\nunfinished")]:
        file = vault / path
        file.write_text(body)
    rebuild(vault)
    before = snapshot(vault)
    data, report = build(vault), health(vault)
    assert "canary" not in str(data) and "canary" not in str(report)
    paths = [n["path"] for n in data["nodes"]]
    pair = {paths.index(left), paths.index(right)}
    edge, = [e for e in data["edges"] if pair.intersection((e["a"], e["b"]))]
    assert {edge["a"], edge["b"]} == pair and edge["basis"] == "title"
    assert edge["topics"] == ["irrigation", "orchard", "pumps"] and not edge["linkedFrom"]
    connected = {e[k] for e in data["edges"] for k in ("a", "b")}
    assert set(report["isolated"]) == set(range(len(paths))) - connected - set(report["skipped"])
    assert data == build(vault) and snapshot(vault) == before


def test_long_notes_gain_specific_body_evidence_without_losing_saved_links():
    # Four shared terms out of 30 fall below the original 20% cutoff.
    shared = ["solar", "inverter", "battery", "photovoltaic"]
    rows = [shared + [f"{side}{n}" for n in range(26)] for side in ("east", "west")]
    rows += [[term] for row in rows for term in row[4:]]
    nodes = [{"path": f"Library/{i}.md"} for i in range(len(rows))]
    nodes[0]["path"] = DAY
    targets = [{} for _ in nodes]
    targets[1] = {"library/2": 1}
    result = km.graph(nodes, rows, targets, time.monotonic() + 5)
    assert result["edges"] == [
        {"a": 1, "b": 2, "topics": [], "linkedFrom": [1]},
        {"a": 0, "b": 1, "topics": sorted(shared), "linkedFrom": [], "basis": "body"}]


@pytest.mark.parametrize("titles", [
    ["Solar battery", "Battery solar"],
    ["Final Draft Version PDF Atlas", "Final Draft Version PDF Atlas"],
    ["Ceramic clay sculpture", "Cloud backup restore"],
    ["Identical recurring boilerplate"] * 8,
])
def test_weak_title_signals_stay_isolated(titles):
    nodes = [{"path": f"Library/Common folder prefix/{title} {i}.md"} for i, title in enumerate(titles)]
    data = km.graph(nodes, [["placeholder"]] * len(nodes), [{}] * len(nodes), time.monotonic() + 5)
    assert not data["edges"]


def test_additional_degree_bound_and_stable_ties():
    nodes = [{"path": f"Library/Solar inverter installation {i}.md"} for i in range(4)]
    terms = [["placeholder"]] * 4
    edges = km.graph(nodes, terms, [{}] * 4, time.monotonic() + 5)["edges"]
    assert edges and edges == km.graph(nodes, terms, [{}] * 4, time.monotonic() + 5)["edges"]
    assert all(sum(i in (e["a"], e["b"]) for e in edges) <= 2 for i in range(4))


def test_synthetic_relevance_baseline():
    from scripts.benchmark_connections import evaluate
    assert evaluate() == {
        "useful": 2, "missed": 0, "unexpected": 0, "isolated": 4,
        "suggested": ["cross_collection", "title"],
    }


def test_dismissal_ids_survive_reindex_and_exclude_saved_edges(vault):
    def keys():
        data = build(vault)
        result = {}
        for edge in data["edges"]:
            if edge["linkedFrom"]:
                assert "dismissalId" not in edge
            else:
                pair = tuple(data["nodes"][edge[k]]["path"] for k in ("a", "b"))
                result[pair] = edge["dismissalId"]
        return result
    before = keys()
    assert before and len(set(before.values())) == len(before)
    assert all(len(bytes.fromhex(key)) == 32 for key in before.values())
    (vault / "Library/AAA.md").write_text("xylophone")
    rebuild(vault)
    assert keys() == before


def test_series_prefix_requires_subject_overlap():
    nodes = [{"path": "Library/Practical Garden Workshop - " + suffix + ".md"}
             for suffix in ("Soil drainage", "Winter tools", "Soil testing")]
    edges = km.graph(nodes, [["placeholder"]] * 3, [{}] * 3, time.monotonic() + 5)["edges"]
    assert [(e["a"], e["b"]) for e in edges] == [(0, 2)]


def test_saved_link_survives_recurring_vocabulary():
    nodes = [{"path": f"Journal/{i}.md"} for i in range(2)]
    rows = [["morning", "agenda", "checklist"]] * 2
    edge, = km.graph(nodes, rows, [{"journal/1": 1}, {}], time.monotonic() + 5)["edges"]
    assert edge["linkedFrom"] == [0]


def test_series_numbers_and_repeated_publication_boilerplate():
    nodes = [{"path": f"Library/Useful Camera Guide Issue {i}.md"} for i in range(2)]
    assert not km.graph(nodes, [["lens", "aperture"]] * 2, [{}, {}], time.monotonic() + 5)["edges"]
    nodes = [{"path": f"Library/{i}.md"} for i in range(3)]
    terms = [["magazine", "press", "club", w] for w in ("trees", "music", "sailing")]
    assert not km.graph(nodes, terms, [{}] * 3, time.monotonic() + 5)["edges"]
