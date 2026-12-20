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
