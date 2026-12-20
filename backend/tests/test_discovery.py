"""Only synthetic files and a private temporary index."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from services import discovery
from services.vault_access import VaultPolicy
from services.vault_index import rebuild_index

ACTIVE = "Journal/current.md"
QUERY = {"source": ACTIVE, "passage": "A nightly stroll to improve sleep"}
BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    for name, text in {
        ACTIVE: "Nightly stroll to improve sleep",
        "Library/copy.md": "Nightly stroll to improve sleep",
        "Library/guide.md": "# Guide\nWalking in the evening for better rest",
        "Journal/duplicate.md": "# Guide\nWalking in the evening for better rest",
        "Journal/history.md": "Evening exercise before sleeping",
        "Library/other.md": "Organize the garden in the evening",
        "Library/hidden/denied.md": "nightly stroll improve sleep classified",
        "Operations/outside.md": "nightly stroll improve sleep",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")
    env = {"NAVIS_ROOT": str(root), "NAVIS_MCP_TIMEZONE": "UTC",
           "NAVIS_MCP_ALLOWED_ROOTS": '["Journal","Library","Operations"]',
           "NAVIS_MCP_DENIED_PATHS": '["Library/hidden"]',
           "NAVIS_MCP_STATE_DIR": str(tmp_path / "state")}
    rebuild_index(VaultPolicy.from_env(env), env["NAVIS_MCP_STATE_DIR"])
    home = tmp_path / "home"
    config = home / ".codex" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text('[mcp_servers.navis_vault_readonly]\nenabled_tools=["search_vault"]\nargs='
                      + json.dumps([str(BACKEND / "navis_vault_mcp.py")])
                      + '\n[mcp_servers.navis_vault_readonly.env]\n'
                      + ''.join(f'{k}={json.dumps(v)}\n' for k, v in env.items()), encoding="utf8")
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    return root


def test_ranked_paraphrase_and_privacy(vault):
    def snapshot():
        return {p: p.read_bytes() for p in vault.rglob("*.md")}
    before = snapshot()
    result = discovery.discover(vault, QUERY)
    assert result["state"] == "ready"
    first, second = result["matches"]
    assert first["path"] in {"Library/guide.md", "Journal/duplicate.md"}
    assert first["line"] == 2 and "better rest" in first["excerpt"]
    assert set(first["reason"]) == {"evening", "walk", "improve", "sleep"}
    assert second["path"] == "Journal/history.md"
    assert "classified" not in json.dumps(result)
    assert discovery.discover(vault, dict(QUERY, source=""))["state"] == "ready"
    assert snapshot() == before


def test_weak_stale_and_unavailable(vault):
    assert discovery.discover(vault, dict(QUERY, passage="evening astronomy"))["state"] == "empty"
    for source in ("Library/hidden/denied.md", "Journal/../Library/guide.md", "Operations/outside.md"):
        assert discovery.discover(vault, dict(QUERY, source=source)) == {"state": "unavailable"}
    assert discovery.discover(vault.parent, QUERY) == {"state": "unavailable"}
    (vault / "Library/other.md").write_text("new text", encoding="utf8")
    assert discovery.discover(vault, QUERY) == {"state": "stale"}


@pytest.mark.parametrize("packaged", [False, True])
def test_native_request(vault, packaged):
    backend = BACKEND
    if packaged:
        backend = vault.parent / "bundle" / "backend"
        config = BACKEND.parent / "frontend/src-tauri/tauri.conf.json"
        for src, dst in json.loads(config.read_text(encoding="utf8"))["bundle"]["resources"].items():
            if dst.startswith("backend/services/") or dst == "backend/native_knowledge_notes.py":
                target = backend.parent / dst
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((config.parent / src).read_bytes())
    response = subprocess.run(
        [sys.executable, str(backend / "native_knowledge_notes.py")], cwd=backend,
        input=json.dumps({"path": "/api/knowledge-notes/related", "body": QUERY}),
        env={**os.environ, "NAVIS_ROOT": str(vault)}, capture_output=True, text=True, check=True,
    )
    assert json.loads(response.stdout)["body"]["state"] == "ready"


def test_web_route_is_local_only(vault):
    import ast
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.testclient import TestClient

    # Load the actual handler without starting unrelated personal Vault services.
    tree = ast.parse((BACKEND / "main.py").read_text(encoding="utf8"))
    route = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "related_notes")
    app = FastAPI()
    scope = {"app": app, "HTTPException": HTTPException, "NAVIS_ROOT": str(vault), "Request": Request}
    exec(compile(ast.Module(body=[route], type_ignores=[]), "main.py", "exec"), scope)
    with TestClient(app, client=("127.0.0.1", 50000)) as local:
        assert local.post("/api/knowledge-notes/related", json=QUERY).json()["state"] == "ready"
    with TestClient(app, client=("192.0.2.1", 50000)) as remote:
        assert remote.post("/api/knowledge-notes/related", json=QUERY).status_code == 403
