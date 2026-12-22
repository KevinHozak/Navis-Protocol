"""Disposable Vault only. Verify both directions and byte-level write boundaries."""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from services import wikilinks as links
from services.vault_index import rebuild_index
from services.vault_access import VaultPolicy

BACKEND = Path(__file__).resolve().parents[1]
DAY = "Journal/2026/12/2026-12-12.md"
GUIDE = "Library/Reading/Rest Guide.md"
OTHER = "Library/History/Rest Guide.md"
HIDDEN = "Library/Hidden/Private.md"
ENDPOINT = "/api/knowledge-notes/wikilinks"


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def preview(root, source=DAY):
    return links.wikilinks(root, {"action": "preview", "source": source})


def accept(root, pair):
    return links.wikilinks(root, {"action": "apply", "source": pair["notes"][0]["path"],
                                  "accepted": pair["notes"]})


def selected(root):
    result = preview(root)
    assert result["state"] == "ready", result
    return next(pair for pair in result["pairs"] if pair["notes"][1]["path"] == GUIDE)


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    for name, data in {
        DAY: b"\xef\xbb\xbf---\r\ntags: [test]\r\n---\r\nNightly stroll to improve sleep\r\n[[Unrelated]]",
        GUIDE: b"# Article\nWalking in the evening for better rest\n",
        OTHER: b"Evening walk for better sleep",
        HIDDEN: b"Evening walk for better sleep secretcanary",
        "Library/Weak.md": b"Walking by the river",
        "Journal/2026/11/2026-12-01.md": b"Evening walk for better sleep",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    env = {"NAVIS_ROOT": str(root), "NAVIS_MCP_TIMEZONE": "UTC",
           "NAVIS_MCP_ALLOWED_ROOTS": '["Journal","Library"]',
           "NAVIS_MCP_DENIED_PATHS": '["Library/Hidden"]',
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
    rebuild(root)
    return root


def rebuild(root):
    env = links.settings(Path.home() / links.CONFIG)
    assert Path(env["NAVIS_ROOT"]) == root
    rebuild_index(VaultPolicy.from_env(env), env["NAVIS_MCP_STATE_DIR"])


def test_review_save_navigate_and_repeat(vault):
    original = snapshot(vault)
    result = preview(vault)
    assert len(result["pairs"]) == 2
    assert "secretcanary" not in str(result) and "Private" not in str(result)
    pair = selected(vault)
    assert pair["date"] == "2026-12-12" and pair["ambiguous"]
    assert pair["notes"][0]["line"] == 4 and "Walking" in pair["notes"][1]["excerpt"]
    assert len(preview(vault, GUIDE)["pairs"]) == 1
    assert snapshot(vault) == original
    assert accept(vault, pair)["state"] == "saved"
    expected = {**original, DAY: original[DAY] + b"\r\n\r\n- [[Library/Reading/Rest Guide]]\r\n",
                GUIDE: original[GUIDE] + b"\n- [[Journal/2026/12/2026-12-12]]\n"}
    assert snapshot(vault) == expected
    for source, target in [(DAY, GUIDE), (GUIDE, DAY)]:
        opened = links.wikilinks(vault, {"action": "open", "source": source, "target": target[:-3]})
        assert opened == {"state": "opened", "path": target, "text": expected[target].decode("utf-8-sig")}
    assert accept(vault, pair)["state"] == "linked"
    assert preview(vault)["state"] == "stale"
    rebuild(vault)
    assert preview(vault, GUIDE)["state"] == "empty"
    assert snapshot(vault) == expected


def test_existing_alias_is_preserved(vault):
    path = vault / GUIDE
    path.write_bytes(path.read_bytes() + b"[[2026-12-12|Earlier]]\n")
    rebuild(vault)
    original = snapshot(vault)
    pair = selected(vault)
    assert not pair["notes"][1]["append"]
    assert accept(vault, pair)["state"] == "saved"
    assert path.read_bytes() == original[GUIDE]
    assert links.wikilinks(vault, {"action": "open", "source": GUIDE, "target": "2026-12-12"})["path"] == DAY


@pytest.mark.parametrize("event", ["rename", "deny", "delete", "edit", "tamper", "source"])
def test_recheck_before_any_write(vault, event):
    pair = selected(vault)
    if event == "rename":
        (vault / GUIDE).rename(vault / "Library/moved.md")
    elif event == "deny":
        config = Path.home() / links.CONFIG
        config.write_text(config.read_text().replace("Library/Hidden", "Library/Reading"))
    elif event == "delete":
        (vault / GUIDE).unlink()
    elif event == "tamper":
        pair["notes"][0]["append"] = "arbitrary content"
    else:
        (vault / (GUIDE if event == "edit" else DAY)).write_bytes(b"Changed")
    before = snapshot(vault)
    assert accept(vault, pair) in ({"state": "changed"}, {"state": "unavailable"})
    assert snapshot(vault) == before


@pytest.mark.parametrize("concurrent", [True, False])
def test_failure_on_second_write(vault, monkeypatch, concurrent):
    before = snapshot(vault)
    pair = selected(vault)
    real = links.atomic_bytes

    def write(path, data):
        if path == vault / GUIDE:
            if concurrent:
                (vault / DAY).write_bytes(b"another editor")
            raise OSError("fixture")
        real(path, data)

    monkeypatch.setattr(links, "atomic_bytes", write)
    assert accept(vault, pair)["state"] == ("partial" if concurrent else "skipped")
    if concurrent:
        before[DAY] = b"another editor"
    assert snapshot(vault) == before


def test_open_requires_existing_authorized_link(vault):
    for target in (GUIDE, HIDDEN, "Library/../Hidden/Private", "Unrelated"):
        assert links.wikilinks(vault, {"action": "open", "source": DAY, "target": target}) == {"state": "unavailable"}


def history(root, selected=None, **filters):
    return links.wikilinks(root, {"action": "history-preview" if selected is None else "history-apply",
                                  "selected": selected, "filters": filters})


def test_history_selection_and_replay(vault):
    before = snapshot(vault)
    batch = history(vault)
    assert batch["state"] == "ready" and batch["total"] == 4
    assert HIDDEN not in str(batch) and "secretcanary" not in str(batch)
    options = batch["options"]
    pairs = [o for o in options if "tag" not in o]
    assert len(pairs) == 2
    pair = next(o for o in pairs if o["notes"][1]["path"] == GUIDE)
    tag = next(o for o in options if o["notes"][0]["path"] == DAY and o.get("tag") == "#area/self")
    assert any(o.get("tag") == "#area/self" and o["notes"][0]["path"] == GUIDE for o in options)
    assert snapshot(vault) == before
    assert history(vault, [])["state"] == "invalid"
    assert history(vault, [tag["id"], "unknown"])["state"] == "changed"
    assert snapshot(vault) == before
    approved = [tag["id"], pair["id"]]
    assert history(vault, approved) == {"state": "saved", "files": sorted([DAY, GUIDE]), "count": 2}
    after = snapshot(vault)
    assert after[DAY] == before[DAY] + b"\r\n\r\n#area/self\r\n" + pair["notes"][0]["append"].encode()
    assert after[GUIDE] == before[GUIDE] + pair["notes"][1]["append"].encode()
    assert {p for p in before if before[p] != after[p]} == {DAY, GUIDE}
    assert history(vault, approved)["state"] == "stale"
    rebuild(vault)
    assert history(vault, approved)["state"] == "changed"
    assert not any(o.get("tag") == "#area/self" and o["notes"][0]["path"] == DAY
                   for o in history(vault)["options"])
    assert snapshot(vault) == after


def test_history_filters_and_pages(vault):
    for i in range(7):
        (vault / f"Library/Test{i}.md").write_text("~~~" if i == 1 else "quiet")
    rebuild(vault)
    first = history(vault, query="TEST", folder="Library")
    assert len(first["rows"]) == 5 and first["more"] and first["rows"][1]["skipped"]
    second = history(vault, query="Test", after=first["rows"][-1]["path"])
    assert len(second["rows"]) == 2 and not second["more"]
    assert history(vault, folder="Journal", end="2026-12-11")["total"] == 0
    day = history(vault, folder="Journal", start="2026-12-12", end="2026-12-12")
    assert day["total"] == 1 and day["rows"][0]["path"] == DAY
    assert any(GUIDE in str(o) for o in day["options"])


@pytest.mark.parametrize("event", ["deny", "changed", "failure", "concurrent"])
def test_history_recheck_and_rollback(vault, monkeypatch, event):
    key = next(o["id"] for o in history(vault)["options"] if len(o["notes"]) == 2 and GUIDE in str(o))
    if event == "deny":
        config = Path.home() / links.CONFIG
        config.write_text(config.read_text().replace("Library/Hidden", "Library/Reading"))
    elif event == "changed":
        (vault / GUIDE).write_bytes(b"edited")
    else:
        real = links.atomic_bytes

        def fail(path, data):
            if path == vault / GUIDE:
                if event == "concurrent":
                    (vault / DAY).write_bytes(b"another editor")
                raise OSError("fixture")
            real(path, data)

        monkeypatch.setattr(links, "atomic_bytes", fail)
    before = snapshot(vault)
    result = history(vault, [key])
    assert result["state"] == {"failure": "skipped", "concurrent": "partial"}.get(event, "stale")
    if event == "concurrent":
        before[DAY] = b"another editor"
    assert snapshot(vault) == before


@pytest.mark.parametrize("action", ["preview", "history-preview"])
def test_packaged_adapter(vault, action):
    package = vault.parent / "bundle"
    config = BACKEND.parent / "frontend/src-tauri/tauri.conf.json"
    for src, dst in json.loads(config.read_text(encoding="utf8"))["bundle"]["resources"].items():
        if dst.startswith("backend/services/") or dst == "backend/native_knowledge_notes.py":
            target = package / dst
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((config.parent / src).read_bytes())
    result = subprocess.run([sys.executable, str(package / "backend/native_knowledge_notes.py")],
                            input=json.dumps({"path": ENDPOINT, "body": {"source": GUIDE, "action": action}}),
                            cwd=package, env={**os.environ, "NAVIS_ROOT": str(vault)}, text=True,
                            capture_output=True, check=True)
    assert json.loads(result.stdout)["body"]["state"] == "ready"


def test_local_web(vault):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.testclient import TestClient
    tree = ast.parse((BACKEND / "main.py").read_text(encoding="utf8"))
    route = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "review_wikilinks")
    app = FastAPI()
    scope = {"app": app, "HTTPException": HTTPException, "NAVIS_ROOT": str(vault), "Request": Request}
    exec(compile(ast.Module(body=[route], type_ignores=[]), "main.py", "exec"), scope)
    with TestClient(app, client=("127.0.0.1", 50000)) as local:
        assert local.post(ENDPOINT, json={"source": DAY, "action": "preview"}).json()["state"] == "ready"
    with TestClient(app, client=("192.0.2.1", 50000)) as remote:
        assert remote.post(ENDPOINT, json={"source": DAY, "action": "preview"}).status_code == 403


def test_ambiguous_short_link_does_not_claim_a_specific_target(vault):
    path = vault / DAY
    original = path.read_bytes() + b"\r\n[[Rest Guide|Earlier]]"
    path.write_bytes(original)
    rebuild(vault)
    assert links.wikilinks(vault, {"source": DAY, "action": "open", "target": "Rest Guide"}) == {"state": "unavailable"}
    pair = selected(vault)
    assert pair["ambiguous"] and "[[Library/Reading/Rest Guide]]" in pair["notes"][0]["append"]
    assert accept(vault, pair)["state"] == "saved"
    assert path.read_bytes().startswith(original)
    assert accept(vault, pair)["state"] == "linked"


def test_metadata_and_fenced_examples_are_not_evidence(vault):
    (vault / DAY).write_bytes(b"---\nexample: Evening walk better sleep\n---\n~~~\nEvening walk better sleep\n~~~")
    rebuild(vault)
    assert preview(vault) == {"state": "empty", "pairs": []}


def test_reserved_filename_exact_preview_navigation_and_replay(vault):
    special = "Library/Reading/Rate #1 [50%] %20.md"
    (vault / GUIDE).rename(vault / special)
    rebuild(vault)
    before = snapshot(vault)
    pair = next(p for p in preview(vault)["pairs"] if p["notes"][1]["path"] == special)
    target = "Library/Reading/Rate %231 %5B50%25%5D %2520"
    assert pair["notes"][0]["append"] == f"\r\n\r\n- [[{target}]]\r\n"
    assert snapshot(vault) == before
    assert accept(vault, pair)["state"] == "saved"
    for note in pair["notes"]:
        before[note["path"]] += note["append"].encode()
    assert links.wikilinks(vault, {"source": DAY, "action": "open", "target": target})["path"] == special
    assert accept(vault, pair)["state"] == "linked"
    assert snapshot(vault) == before


def test_encoded_heading_alias_deduplicates(vault):
    raw = "Library/Reading/Rest%20Guide.md#Article"
    original = (vault / DAY).read_bytes() + f"\r\n[[{raw}|Read]]".encode()
    (vault / DAY).write_bytes(original)
    rebuild(vault)
    pair = selected(vault)
    assert not pair["notes"][0]["append"]
    assert accept(vault, pair)["state"] == "saved"
    assert (vault / DAY).read_bytes() == original
    assert links.wikilinks(vault, {"source": DAY, "action": "open", "target": raw})["line"] == 1


def test_relative_navigation_stays_in_scope(vault):
    denied = ["../../Journal/2026/12/2026-12-12", "%2e%2e/Weak", "..%2FWeak",
              "../Hidden/Private", "Rest Guide", "Library/../Library/Weak", "image.png"]
    valid = ["../Weak#One%20two", "../Weak#^here", "../Weak#Duplicate", "#Local"]
    (vault / GUIDE).write_text("# Local\n" + "\n".join(f"[[{s}|Alias]]" for s in denied + valid))
    (vault / "Library/Weak.md").write_text("# One two\nwords ^here\n# Duplicate\n# Duplicate\n")

    def navigate(target):
        return links.wikilinks(vault, {"source": GUIDE, "action": "open", "target": target})

    for raw in denied + ["../Weak"]:
        assert navigate(raw) == {"state": "unavailable"}
    assert [navigate(raw)["line"] for raw in valid] == [1, 2, None, 1]
    (vault / "Library/Weak.md").rename(vault / "Library/Moved.md")
    assert navigate(valid[0]) == {"state": "unavailable"}


def test_case_colliding_destinations_block_writes():
    catalog = links.Catalog([GUIDE, GUIDE.lower(), DAY])
    assert catalog.resolve(DAY, GUIDE)[0] == "ambiguous"
    assert not catalog.unique(GUIDE)


def test_moved_link_preview_preserves_anchor_and_alias(vault):
    policy = VaultPolicy.from_env(links.settings(Path.home() / links.CONFIG))
    raw = "[[Library/Old/Rest%20Guide#Article|read this]]"
    (vault / DAY).write_bytes(links.BOM + ("Before " + raw + " after\r\n" + raw).encode())
    before = snapshot(vault)
    note = links.read(policy, DAY)
    rows = links.repair_previews(policy, note, links.Catalog([DAY, GUIDE]))
    assert [(r["line"], r["column"]) for r in rows] == [(1, 8), (2, 1)]
    assert rows[0]["before"] == raw and rows[0]["context"] == "Before " + raw + " after"
    assert rows[0]["after"] == "[[Library/Reading/Rest Guide#Article|read this]]"
    assert rows[0]["target_digest"] == links.read(policy, GUIDE).digest
    ambiguous = links.repair_previews(policy, note, links.Catalog([DAY, GUIDE, OTHER]))
    assert all(r["kind"] == "ambiguous" and "after" not in r for r in ambiguous)
    assert snapshot(vault) == before


def test_repair_preview_skips_unsafe_and_unverified_links(vault):
    policy = VaultPolicy.from_env(links.settings(Path.home() / links.CONFIG))
    (vault / DAY).write_text("[[Library/Hidden/Rest Guide]] [[Library/Old/Rest Guide#Missing]] "
                             "[[scan.pdf]] [[https://invalid]] [[Missing]]")
    rows = links.repair_previews(policy, links.read(policy, DAY), links.Catalog([DAY, GUIDE]))
    assert [r["kind"] for r in rows] == ["unresolved", "unresolved", "attachment", "unsupported", "unresolved"]
    assert not any("after" in row for row in rows)


def repair_fixture(vault):
    from services.knowledge_map import knowledge_map
    (vault / OTHER).unlink()
    link = "[[Library/Former/Rest%20Guide#Article|Sleep 💤]]"
    (vault / DAY).write_bytes(links.BOM + ("前 " + link + " then " + link + "\r\nTail").encode())
    rebuild(vault)
    health = knowledge_map(vault, {"action": "health"})
    finding, = health["links"]
    body = {"source": health["nodes"][finding["source"]]["path"], "line": finding["line"],
            "generation": health["generation"]}
    result = links.wikilinks(vault, dict(body, action="repair-preview"))
    assert result["state"] == "ready" and len(result["rows"]) == 2
    return dict(body, action="repair-apply", approved=True, accepted=result["rows"][1])


def test_repair_from_dashboard_requires_one_explicit_approval(vault):
    from services.knowledge_map import knowledge_map
    body = repair_fixture(vault)
    original = snapshot(vault)
    for value in (None, False, 1, "yes"):
        assert links.wikilinks(vault, dict(body, approved=value))["state"] == "invalid"
    assert snapshot(vault) == original
    assert links.wikilinks(vault, body)["state"] == "saved"
    old = b"Library/Former/Rest%20Guide"
    start = original[DAY].rindex(old)
    expected = original[DAY][:start] + original[DAY][start:].replace(old, b"Library/Reading/Rest Guide", 1)
    assert links.wikilinks(vault, body)["state"] == "stale"
    rebuild(vault)
    assert links.wikilinks(vault, body)["state"] == "stale"
    assert snapshot(vault) == {**original, DAY: expected}
    health = knowledge_map(vault, {"action": "health"})
    assert len(health["links"]) == 1
    body["generation"] = health["generation"]
    row, = links.wikilinks(vault, dict(body, action="repair-preview"))["rows"]
    assert links.wikilinks(vault, dict(body, accepted=row))["state"] == "saved"
    rebuild(vault)
    assert knowledge_map(vault, {"action": "health"})["links"] == []


@pytest.mark.parametrize("event", ["duplicate", "moved", "restored", "denied", "source", "target",
                                   "tampered", "reindexed", "line", "revoked"])
def test_repair_fails_closed(vault, event, monkeypatch):
    body = repair_fixture(vault)
    if event == "duplicate":
        (vault / OTHER).write_text("duplicate")
    elif event == "moved":
        (vault / GUIDE).rename(vault / "Library/Rest Guide.md")
    elif event == "restored":
        (vault / "Library/Former").mkdir()
        (vault / "Library/Former/Rest Guide.md").write_text("back")
    elif event == "denied":
        config = Path.home() / links.CONFIG
        config.write_text(config.read_text().replace("Library/Hidden", "Library/Reading"))
    elif event in ("source", "target"):
        path = vault / (DAY if event == "source" else GUIDE)
        info = path.stat()
        path.write_bytes(path.read_bytes()[:-1] + b"x")
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    elif event == "tampered":
        body["accepted"]["after"] = "[[Library/Hidden/Private]]"
    elif event == "reindexed":
        rebuild(vault)
    elif event == "line":
        body["line"] = 2
    else:
        original = links.verify

        def revoked(policy, env, expected):
            if (vault / GUIDE).exists():
                (vault / GUIDE).unlink()
            original(policy, env, expected)
        monkeypatch.setattr(links, "verify", revoked)
    before = (vault / DAY).read_bytes()
    assert links.wikilinks(vault, body)["state"] in ("changed", "stale", "unavailable")
    assert (vault / DAY).read_bytes() == before


def test_health_priorities_and_private_stable_keys(vault):
    from services.knowledge_map import knowledge_map
    (vault / OTHER).unlink()
    source = vault / DAY
    line = "[[Library/Former/Rest%20Guide#Article|Read]] [[Missing]] [[Other]]"
    source.write_text(line + "\n![[Library/Former/Rest Guide]]\n[[Library/Former/Rest Guide#Unknown]]")
    (vault / "Library/Weak.md").write_text("[[Missing]]")
    rebuild(vault)
    before = snapshot(vault)
    data = knowledge_map(vault, {"action": "health"})
    assert data["state"] == "ready" and len(data["repairable"]) == 1
    assert snapshot(vault) == before
    i, = data["repairable"]
    assert data["links"][i]["line"] == 1
    assert len(data["findingIds"]["links"]) == len(set(data["findingIds"]["links"])) == 6
    assert len(set(data["causes"])) == 5
    assert "Former" not in str(data) and "Missing" not in str(data)
    source.write_text("\n" + line)
    rebuild(vault)
    fresh = knowledge_map(vault, {"action": "health"})
    assert fresh["scopeId"] == data["scopeId"]
    assert fresh["findingIds"]["links"][fresh["repairable"][0]] == data["findingIds"]["links"][i]
    assert fresh["links"][fresh["repairable"][0]]["line"] == 2


@pytest.mark.parametrize("field,value", [("line", True), ("line", 1.0), ("column", False)])
def test_dashboard_decision_cannot_authorize_repair(vault, field, value):
    body = repair_fixture(vault)
    before = snapshot(vault)
    for state in ("Reviewed", "Deferred", "Dismissed"):
        assert links.wikilinks(vault, dict(body, approved=state))["state"] == "invalid"
    body["accepted"][field] = value
    assert links.wikilinks(vault, body)["state"] == "changed"
    assert snapshot(vault) == before
