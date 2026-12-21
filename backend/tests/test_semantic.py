"""No model downloads. Exercise index lifecycle using deterministic test vectors."""
from array import array
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3

import pytest

from scripts import refresh_vault_index as worker
from services import semantic, discovery, vault_index as index
from services.vault_access import VaultPolicy
from test_discovery import ACTIVE, QUERY, vault  # noqa: F401

TARGET = "Library/vehicle.md"
QUESTION = {"source": ACTIVE, "passage": "My car will not start"}


@pytest.fixture
def pilot(request):
    root = request.getfixturevalue("vault")
    (root / TARGET).write_text("# Transport\nI cannot get the automobile to run")
    state = root.parent / "state"
    config = Path.home() / ".codex/config.toml"
    (state / "semantic.json").write_text(json.dumps(
        {"enabled": True, "root": str(root), "prefixes": ["Library"]}))
    return root, state, config


def fake(state, texts):
    return [array("f", [1, 0] + [0]*382) if "automobile" in t or "car" in t
            else array("f", [0, 1] + [0]*382) for t in texts]


def paths(state):
    with closing(sqlite3.connect(state / "vault-index.db")) as db:
        return {row[0] for row in db.execute("SELECT path FROM semantic")}


def test_search_permissions_and_deletion(pilot, monkeypatch):
    root, state, config = pilot
    monkeypatch.setattr(semantic, "encode", fake)
    assert worker.refresh(config) == "refreshed"
    assert worker.refresh(config) == "unchanged"
    assert paths(state) == {TARGET, "Library/copy.md", "Library/guide.md", "Library/other.md"}
    match, = discovery.discover(root, QUESTION)["matches"]
    assert match["path"] == TARGET and match["line"] == 2 and match["similarity"] == 1
    assert match["excerpt"] == "I cannot get the automobile to run"
    first = discovery.discover(root, QUERY)["matches"][0]
    assert "similarity" not in first and "sleep" in first["reason"]
    exact = index.search_vault(VaultPolicy.from_env(worker.settings(config)), str(state), {"query": "automobile"})
    assert exact["data"]["matches"][0]["path"] == TARGET
    config.write_text(config.read_text().replace("Library/hidden", "Library/hidden\\\",\\\"Library/other.md"))
    assert discovery.discover(root, QUESTION)["state"] == "stale"
    assert worker.refresh(config) == "refreshed"
    assert "Library/other.md" not in paths(state)
    (root / TARGET).unlink()
    assert discovery.discover(root, QUESTION)["state"] == "stale"
    assert worker.refresh(config) == "refreshed"
    assert TARGET not in paths(state)
    assert discovery.discover(root, QUESTION)["state"] == "empty"


def test_revoke_and_version(pilot, monkeypatch):
    root, state, config = pilot
    monkeypatch.setattr(semantic, "encode", fake)
    worker.refresh(config)
    monkeypatch.setattr(semantic, "VERSION", 99)
    assert discovery.discover(root, QUESTION)["state"] == "empty"
    assert worker.refresh(config) == "refreshed"
    assert discovery.discover(root, QUESTION)["state"] == "ready"
    (state / "semantic.json").unlink()
    assert discovery.discover(root, QUESTION)["state"] == "empty"
    assert worker.refresh(config) == "refreshed"
    with closing(sqlite3.connect(state / "vault-index.db")) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic'").fetchone()


def test_broken_vectors_or_runtime(pilot, monkeypatch):
    root, state, config = pilot
    monkeypatch.setattr(semantic, "encode", fake)
    worker.refresh(config)
    with closing(sqlite3.connect(state / "vault-index.db")) as db, db:
        db.execute("UPDATE semantic SET vector=zeroblob(1536)")
    assert discovery.discover(root, QUESTION)["state"] == "empty"
    assert discovery.discover(root, QUERY)["state"] == "ready"

    def missing(*args):
        raise ImportError

    monkeypatch.setattr(semantic, "encode", missing)
    (root / TARGET).write_text("Another passage about an automobile")
    assert worker.refresh(config) == "refreshed"
    assert discovery.discover(root, QUERY)["state"] == "ready"
    assert discovery.discover(root, QUESTION)["state"] == "empty"


def test_live_digest_check(pilot, monkeypatch):
    root, state, config = pilot
    monkeypatch.setattr(semantic, "encode", fake)
    worker.refresh(config)
    path = root / TARGET
    info = path.stat()
    path.write_bytes(path.read_bytes().replace(b"automobile", b"watermelon"))
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert discovery.discover(root, QUESTION)["state"] == "stale"


@pytest.mark.skipif(not os.environ.get("NAVIS_TEST_MODEL"), reason="Optional local MiniLM assets")
def test_local_model(pilot):
    root, state, config = pilot
    assets = state / "semantic-model"
    assets.mkdir()
    for name in semantic.ASSETS:
        shutil.copyfile(Path(os.environ["NAVIS_TEST_MODEL"]) / name, assets / name)
    worker.refresh(config)
    first = discovery.discover(root, QUESTION)["matches"][0]
    assert first["path"] == TARGET and first["similarity"] >= semantic.THRESHOLD
    (assets / "model.onnx").write_bytes(b"untrusted")
    assert discovery.discover(root, QUESTION)["state"] == "empty"
    assert discovery.discover(root, QUERY)["state"] == "ready"
