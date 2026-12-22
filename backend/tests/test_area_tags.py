"""Only disposable, denied-by-default examples and local adapters."""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from services import area_tags as tags
from services.vault_access import VaultPolicy
from services.vault_index import rebuild_index

BACKEND = Path(__file__).resolve().parents[1]
SOURCE = "Library/Notes/Evening.md"
EXAMPLE = "Library/Examples/Rest.md"
DENIED = "Library/hidden/Canary.md"
URL = "/api/knowledge-notes/area-tags"


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*.md")}


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    for name, text in {
        EXAMPLE: "---\ntags:\n  - area/self\n---\nAn evening walk for better sleep",
        DENIED: "Evening walk for better sleep #area/office",
        "Library/Examples/Private.md": "Canyon climbing equipment #area/world",
        "Library/Examples/False.md": "~~~\n#area/finance\n~~~\n",
        "Journal/test.md": "Nightly stroll to improve rest #area/home",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")
    env = {"NAVIS_ROOT": str(root), "NAVIS_MCP_TIMEZONE": "UTC",
           "NAVIS_MCP_ALLOWED_ROOTS": '["Journal","Library"]',
           "NAVIS_MCP_DENIED_PATHS": '["Library/hidden"]',
           "NAVIS_MCP_STATE_DIR": str(tmp_path / "state")}
    home = tmp_path / "home"
    config = home / ".codex/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text('[mcp_servers.navis_vault_readonly]\nenabled_tools=["search_vault"]\nargs='
                      + json.dumps([str(BACKEND / "navis_vault_mcp.py")])
                      + '\n[mcp_servers.navis_vault_readonly.env]\n'
                      + ''.join(f'{k}={json.dumps(v)}\n' for k, v in env.items()), encoding="utf8")
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    rebuild_index(VaultPolicy.from_env(env), env["NAVIS_MCP_STATE_DIR"])
    (root / SOURCE).parent.mkdir()
    (root / SOURCE).write_bytes(b"\xef\xbb\xbf---\r\ntags: [manual, 'area/home']\r\nlabel: keep\r\n---\r\n"
                                b"Nightly stroll to improve rest.\r\nFamily garden. Budget for taxes. #manual")
    return root


def request(vault, action="preview", source=SOURCE, **kwargs):
    return tags.area_tags(vault, dict(source=source, action=action, **kwargs))


def test_ranked_paraphrase_multilabel_manual_tag_and_dismiss(vault):
    before = snapshot(vault)
    preview = request(vault)
    assert preview["state"] == "ready"
    assert [s["tag"] for s in preview["suggestions"]] == ["#area/self", "#area/finance"]
    assert preview["suggestions"][0]["example"] == EXAMPLE
    assert "Canary" not in str(preview)
    assert request(vault, "rail", sector="DOMESTIC")["paths"] == [SOURCE]
    assert request(vault, "rail", sector="FRONT")["paths"] == []
    assert snapshot(vault) == before


def test_apply_subset_before_refresh_and_replay(vault):
    before = snapshot(vault)
    args = dict(digest=request(vault)["digest"], selected=["#area/finance"])
    assert request(vault, "apply", **args)["state"] == "saved"
    expected = {**before, SOURCE: before[SOURCE] + b"\r\n\r\n#area/finance\r\n"}
    assert snapshot(vault) == expected
    assert request(vault, "rail", sector="GAUNTLET")["paths"] == [SOURCE]
    assert request(vault, "rail", sector="SANCTUM")["paths"] == [EXAMPLE]
    assert request(vault, "open", sector="GAUNTLET")["state"] == "opened"
    assert request(vault, "open", sector="FRONT")["state"] == "unavailable"
    assert request(vault, "apply", **args)["state"] == "linked"
    assert [s["tag"] for s in request(vault)["suggestions"]] == ["#area/self"]
    assert snapshot(vault) == expected


@pytest.mark.parametrize("text,expected", [
    ("Walk walks walking", []),
    ("Saturn has rings", []),
    ("Household plumbing repairs and cleaning", ["#area/home"]),
    ("Airline itinerary with a hostel", ["#area/world"]),
    ("Customer standup with coworkers", ["#area/office"]),
    ("Meditation routine for insomnia", ["#area/self"]),
    ("Loan payments and banking", ["#area/finance"]),
    ("Climbing equipment for a canyon", ["#area/world"]),
    ("---\ntags:\n  - area/world\n---\nFlight and hotel", []),
    ("~~~\nFlight and hotel\n~~~\n<!-- family garden -->", []),
])
def test_topics(vault, text, expected):
    (vault / SOURCE).write_text(text, encoding="utf8")
    result = request(vault)
    assert result["state"] == ("ready" if expected else "empty")
    assert [s["tag"] for s in result["suggestions"]] == expected


@pytest.mark.parametrize("event", ["edit", "deny", "delete", "forged", "repeat", "missing", "stale"])
def test_revalidate(vault, event):
    digest = request(vault)["digest"]
    selected = ["#area/self"]
    config = Path.home() / tags.CONFIG
    if event == "edit":
        (vault / SOURCE).write_bytes(b"Changed")
    if event == "delete":
        (vault / SOURCE).unlink()
    if event in ("deny", "stale"):
        config.write_text(config.read_text().replace("Library/hidden", "Library/Notes" if event == "deny" else "Library/Examples"))
    if event == "forged":
        selected = ["#area/office"]
    if event == "repeat":
        selected *= 2
    if event == "missing":
        (vault.parent / "state/vault-index.db").unlink()
    before = snapshot(vault)
    result = request(vault, "apply", selected=selected, digest=digest)
    assert result["state"] == {"edit": "changed", "forged": "invalid", "repeat": "invalid",
                               "stale": "stale"}.get(event, "unavailable")
    assert snapshot(vault) == before


def test_denied_and_outside(vault):
    for path in (DENIED, "Journal/test.md", "Library/../Journal/test.md", "Library/missing.md"):
        assert request(vault, source=path) == {"state": "unavailable"}
        assert request(vault, "open", source=path, sector="FRONT") == {"state": "unavailable"}


def test_packaged_adapter(vault):
    package = vault.parent / "bundle"
    config = BACKEND.parent / "frontend/src-tauri/tauri.conf.json"
    for src, dst in json.loads(config.read_text(encoding="utf8"))["bundle"]["resources"].items():
        if dst.startswith("backend/services/") or dst == "backend/native_knowledge_notes.py":
            target = package / dst
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((config.parent / src).read_bytes())
    response = subprocess.run([sys.executable, str(package / "backend/native_knowledge_notes.py")],
                              input=json.dumps({"path": URL, "body": {"action": "preview", "source": SOURCE}}),
                              text=True, capture_output=True, cwd=package, check=True,
                              env={**os.environ, "NAVIS_ROOT": str(vault)})
    assert json.loads(response.stdout)["body"] == request(vault)


def test_loopback_only(vault):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.testclient import TestClient
    app = FastAPI()
    tree = ast.parse((BACKEND / "main.py").read_text(encoding="utf8"))
    route = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "review_area_tags")
    scope = {"app": app, "HTTPException": HTTPException, "NAVIS_ROOT": str(vault), "Request": Request}
    exec(compile(ast.Module(body=[route], type_ignores=[]), "main.py", "exec"), scope)
    with TestClient(app, client=("127.0.0.1", 50000)) as local:
        assert local.post(URL, json={"source": SOURCE, "action": "preview"}).json() == request(vault)
    with TestClient(app, client=("192.0.2.1", 50000)) as remote:
        assert remote.post(URL, json={"source": SOURCE, "action": "preview"}).status_code == 403


def test_apply_both_and_find_under_each_sector(vault):
    source = vault / SOURCE
    source.write_bytes(b"Daily exercise routine and tax budget\n")
    preview = request(vault)
    assert request(vault, "apply", digest=preview["digest"],
                   selected=[s["tag"] for s in preview["suggestions"]])["state"] == "saved"
    assert source.read_bytes() == b"Daily exercise routine and tax budget\n\n#area/finance #area/self\n"
    for sector in ("GAUNTLET", "SANCTUM"):
        assert SOURCE in request(vault, "rail", sector=sector)["paths"]
    assert request(vault)["state"] == "empty"


def test_changed_between_analysis_and_lock(vault, monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def race(*args):
        (vault / SOURCE).write_bytes(b"New draft")
        yield

    monkeypatch.setattr(tags, "review_lock", race)
    result = request(vault, "apply", digest=request(vault)["digest"], selected=["#area/self"])
    assert result == {"state": "changed"}
    assert (vault / SOURCE).read_bytes() == b"New draft"


def test_existing_tag_formats():
    from services.tag_metadata import vocabulary
    text = """---
tags: [Sleep, 'Rest', "#Calm", area/self]
title: "#ignore"
---
**Tags:** `#sleep` `#routine`
Tags:
C++, dot.net, Two words
#REST and #sleep
`#ignore`
<!-- #ignore -->
~~~
#ignore
~~~
"""
    assert tags.analyze("Tags: some words #area/home")[0] == {"#area/home"}
    keys = vocabulary(text)
    assert set(keys) == {"sleep", "rest", "calm", "area/self", "routine", "c++", "dot.net", "two words"}
    assert keys["sleep"] == {("Sleep", "YAML"), ("sleep", "Markdown field"), ("sleep", "Hashtag")}
    assert set(vocabulary("---\ntags:\n  - sleep\n  - 'health'\n---\n")) == {"sleep", "health"}
    assert set(vocabulary("---\ntags:\nsleep, health\n---\n")) == {"sleep", "health"}


def test_review_and_remove(vault):
    from services.knowledge_map import knowledge_map
    from services.wikilinks import CONFIG
    from services.vault_settings import settings
    (vault / EXAMPLE).write_text("---\ntags: [area/self, Manual]\n---\nEvening routine")
    (vault / DENIED).write_text("#NeverExpose #manual")
    env = settings(Path.home() / CONFIG)
    rebuild_index(VaultPolicy.from_env(env), env["NAVIS_MCP_STATE_DIR"])
    before = snapshot(vault)
    inventory = request(vault, "mapping-list")
    assert inventory == request(vault, "mapping-list")
    assert "neverexpose" not in str(inventory).lower()
    row = next(r for r in inventory["rows"] if r["key"] == "manual")
    assert row["examples"] == sorted([SOURCE, EXAMPLE])
    assert row["aliases"] == ["Manual", "manual"]
    assert row["count"] == 2 and row["approved"] == []
    assert dict(row["overlaps"]) == {("#area/home",): 1, ("#area/self",): 1}
    assert inventory["native"] == {"#area/home": 1, "#area/self": 1, "#area/world": 1}
    chosen = ["#area/finance", "#area/office"]
    args = dict(key="manual", selected=chosen, revision=inventory["revision"])
    assert request(vault, "mapping-save", approved=True, **args)["state"] == "saved"
    assert request(vault, "mapping-save", approved=True, **args)["state"] == "changed"
    for sector in ("FRONT", "GAUNTLET"):
        rail = request(vault, "rail", sector=sector)
        assert set(rail["paths"]) == {SOURCE, EXAMPLE}
        assert rail["origins"][SOURCE] == "Mapped"
        assert request(vault, "open", sector=sector)["state"] == "opened"
    preview = request(vault)
    assert preview["native"] == ["#area/home"] and preview["mapped"] == chosen
    assert "#area/finance" not in [s["tag"] for s in preview["suggestions"]]
    for action in ("map", "trends", "health"):
        data = knowledge_map(vault, {"action": action})
        node = next(n for n in data["nodes"] if n["path"] == SOURCE)
        if action == "health":
            assert data["nodes"].index(node) not in data["untagged"]
        else:
            assert node["tags"] == sorted(chosen + ["#area/home"])
    latest = request(vault, "mapping-list")
    assert request(vault, "mapping-save", approved=True, key="manual", selected=[], revision=latest["revision"])["state"] == "saved"
    assert request(vault, "rail", sector="FRONT")["paths"] == []
    assert request(vault, "open", sector="FRONT")["state"] == "unavailable"
    assert request(vault, "open", sector="DOMESTIC")["state"] == "opened"
    assert "#area/finance" in [s["tag"] for s in request(vault)["suggestions"]]
    assert snapshot(vault) == before


def test_mapping_samples_and_skips(vault):
    for n in range(5):
        (vault / f"Library/{n}.md").write_text("#garden-budget #garden-budget")
    (vault / "Library/Broken.md").write_text("#garden-budget <!--")
    (vault / DENIED).write_text("#garden-budget")
    before = snapshot(vault)
    inventory = request(vault, "mapping-list")
    row = next(r for r in inventory["rows"] if r["key"] == "garden-budget")
    assert row["examples"] == [f"Library/{n}.md" for n in range(3)]
    assert row["count"] == 5 and row["approved"] == []
    assert row["suggested"] == ["#area/finance", "#area/home"]
    assert inventory["skipped"] == 1 and inventory["covered"] == 3
    assert "Canary" not in str(inventory)
    assert snapshot(vault) == before
    assert not list((vault.parent / "state").glob("area-mappings-*"))


def test_unique_mapping_coverage(vault):
    from services.knowledge_map import knowledge_map
    from services.wikilinks import CONFIG
    from services.vault_settings import settings
    (vault / EXAMPLE).write_text("#alpha #beta")
    env = settings(Path.home() / CONFIG)
    rebuild_index(VaultPolicy.from_env(env), env["NAVIS_MCP_STATE_DIR"])
    before = snapshot(vault)
    inventory = request(vault, "mapping-list")
    baseline = inventory["covered"]
    for key, enabled, gain in [("alpha", True, 1), ("beta", True, 1),
                               ("alpha", False, 1), ("beta", False, 0)]:
        selected = ["#area/finance"] if enabled else []
        assert request(vault, "mapping-save", approved=True, key=key, selected=selected,
                       revision=inventory["revision"])["state"] == "saved"
        inventory = request(vault, "mapping-list")
        assert inventory["covered"] == baseline + gain
        assert (EXAMPLE in request(vault, "rail", sector="GAUNTLET")["paths"]) == bool(gain)
        graph = knowledge_map(vault, {"action": "map"})
        node = next(n for n in graph["nodes"] if n["path"] == EXAMPLE)
        assert ("#area/finance" in node["tags"]) == bool(gain)
        health = knowledge_map(vault, {"action": "health"})
        position = next(i for i, n in enumerate(health["nodes"]) if n["path"] == EXAMPLE)
        assert (position not in health["untagged"]) == bool(gain)
    assert snapshot(vault) == before


def test_stale_or_unrecognized_mapping(vault):
    token = request(vault, "mapping-list")["revision"]
    for key, selected in [("forged", ["#area/world"]), ("manual", ["#unknown"]),
                          ("manual", ["#area/home"] * 2)]:
        assert request(vault, "mapping-save", approved=True, key=key, selected=selected, revision=token)["state"] == "invalid"
    (vault / SOURCE).write_text("#manual #new")
    assert request(vault, "mapping-save", approved=True, key="manual", selected=["#area/home"], revision=token)["state"] == "changed"
    assert not list((vault.parent / "state").glob("area-mappings-*"))


def test_guided_queue_counts_only_additional_visible_notes(vault):
    folder = vault / "Library/Examples"
    for n, text in enumerate(["#alpha #beta", "#alpha #beta", "#alpha", "#beta #delta",
                              "#gamma", "#gamma", "#area/home #delta #gamma"]):
        (folder / f"queue-{n}.md").write_text(text)
    (vault / DENIED).write_text("#delta #hidden")
    before = snapshot(vault)
    review = request(vault, "mapping-list")
    base = review["covered"]
    assert review["queue"][:3] == [
        {"key": "alpha", "gain": 3, "overlap": 0, "projected": base + 3},
        {"key": "gamma", "gain": 2, "overlap": 0, "projected": base + 5},
        {"key": "beta", "gain": 1, "overlap": 2, "projected": base + 6},
    ]
    assert not {"delta", "hidden"}.intersection(item["key"] for item in review["queue"])
    assert snapshot(vault) == before
    assert not list((vault.parent / "state").glob("area-mappings-*"))


@pytest.mark.parametrize("approved", [False, None, 1, "yes"])
def test_mapping_requires_explicit_approval(vault, approved):
    review = request(vault, "mapping-list")
    for extra in ({"key": "manual", "selected": ["#area/home"]}, {"changes": {"manual": ["#area/home"]}}):
        args = dict(extra, revision=review["revision"])
        if approved is not None:
            args["approved"] = approved
        assert request(vault, "mapping-save", **args)["state"] == "invalid"
    assert not list((vault.parent / "state").glob("area-mappings-*"))


def test_guided_approval_is_atomic_and_reversible(vault):
    folder = vault / "Library/Examples"
    for n, text in enumerate(["#alpha", "#alpha #beta", "#beta", "#beta #area/home"]):
        (folder / f"case-{n}.md").write_text(text)
    before = snapshot(vault)
    review = request(vault, "mapping-list")
    assert sum(g["count"] for g in review["groups"] if len(g["keys"]) == 2) == 1
    assert any(g["keys"] == ("beta",) and g["sectors"] == ("#area/home",) for g in review["groups"])
    batch = {"alpha": ["#area/self"], "beta": ["#area/finance"]}
    args = dict(revision=review["revision"], approved=True)
    for changes in ({}, {**batch, "hidden": ["#area/self"]}, {**batch, "beta": []},
                    {**batch, "beta": ["#area/missing"]}, list(batch)):
        assert request(vault, "mapping-save", changes=changes, **args)["state"] == "invalid"
    assert not list((vault.parent / "state").glob("area-mappings-*"))
    assert request(vault, "mapping-save", changes=batch, **args)["state"] == "saved"
    assert request(vault, "mapping-save", changes=batch, **args)["state"] == "changed"
    current = request(vault, "mapping-list")
    assert current["covered"] == review["covered"] + 3
    for key in batch:
        assert request(vault, "mapping-save", key=key, selected=[], approved=True,
                       revision=current["revision"])["state"] == "saved"
        current = request(vault, "mapping-list")
    assert current == review and snapshot(vault) == before


def test_changed_guided_source_rejects_batch(vault):
    note = vault / EXAMPLE
    note.write_text("#alpha")
    review = request(vault, "mapping-list")
    note.write_text("#bravo")
    assert request(vault, "mapping-save", revision=review["revision"], approved=True,
                   changes={"alpha": ["#area/self"]})["state"] == "changed"
    assert not list((vault.parent / "state").glob("area-mappings-*"))


def test_mapping_rechecks_digest_under_lock(vault, monkeypatch):
    from contextlib import contextmanager
    from services import area_mappings

    note = vault / EXAMPLE
    note.write_bytes(b"#alpha")
    review = request(vault, "mapping-list")

    @contextmanager
    def race(*args):
        info = note.stat()
        note.write_bytes(b"#bravo")
        os.utime(note, ns=(info.st_atime_ns, info.st_mtime_ns))
        yield

    monkeypatch.setattr(area_mappings, "review_lock", race)
    result = request(vault, "mapping-save", approved=True, revision=review["revision"],
                     changes={"alpha": ["#area/home"]})
    assert result["state"] == "changed"
    assert not list((vault.parent / "state").glob("area-mappings-*"))
