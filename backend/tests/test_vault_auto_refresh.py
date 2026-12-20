"""Only disposable Vaults and synthetic search terms."""
import json
import os

import pytest

from scripts import refresh_vault_index as worker
from services.vault_access import VaultAccessError, VaultPolicy
from services.vault_index import search_vault
from test_vault_mcp import Wire


@pytest.fixture
def setup(tmp_path):
    vault = tmp_path / "fixture"
    docs = vault / "Documentation"
    docs.mkdir(parents=True)
    (vault / "Journal").mkdir()
    (vault / "Journal/a.md").write_text("outsidecanary")
    (docs / "hidden.md").write_text("deniedcanary")
    (docs / "one.md").write_bytes(b"orchard")
    config = tmp_path / "config.toml"
    env = dict(NAVIS_ROOT=str(vault), NAVIS_MCP_STATE_DIR=str(tmp_path / "private"),
               NAVIS_MCP_TIMEZONE="UTC", NAVIS_MCP_ALLOWED_ROOTS='["Documentation"]',
               NAVIS_MCP_DENIED_PATHS='["Documentation/hidden.md"]',
               NAVIS_MCP_ENABLE_JOURNAL_APPEND="0")
    config.write_text(
        "[mcp_servers.navis_vault_readonly]\n"
        f"args = [{json.dumps(str(worker.BACKEND / 'navis_vault_mcp.py'))}]\n"
        'enabled_tools = ["search_vault"]\n[mcp_servers.navis_vault_readonly.env]\n'
        + "".join(f"{k} = {json.dumps(v)}\n" for k, v in env.items()), encoding="utf8")
    return config, docs, env, tmp_path / "private/vault-index.db"


def test_running_readonly_peer_observes_successive_generations(setup):
    config, docs, env, db = setup
    assert worker.refresh(config) == "refreshed"
    original = db.read_bytes()
    assert b"deniedcanary" not in original and b"outsidecanary" not in original
    assert worker.refresh(config) == "unchanged" and db.read_bytes() == original
    peer = Wire({**os.environ, **env})
    def search(term):
        result = peer.call("tools/call", {"name": "search_vault", "arguments": {"query": term}})
        return result["result"]["structuredContent"]
    try:
        peer.start()
        assert search("orchard")["coverage"]["index_state"] == "current"
        (docs / "one.md").write_bytes(b"newfruit")
        stale = search("newfruit")
        assert stale["error"]["code"] == "index_stale" and "data" not in stale
        assert db.read_bytes() == original
        assert worker.refresh(config) == "refreshed"
        assert search("newfruit")["data"]["matches"][0]["snippet"] == "newfruit"
        assert not search("orchard")["data"]["matches"]
        extra = docs / "extra.md"
        extra.write_bytes(b"newtopic")
        assert worker.refresh(config) == "refreshed"
        assert search("newtopic")["data"]["matches"]
        moved = extra.rename(docs / "renamed.md")
        assert worker.refresh(config) == "refreshed"
        assert search("newtopic")["data"]["matches"][0]["path"] == "Documentation/renamed.md"
        moved.unlink()
        assert worker.refresh(config) == "refreshed"
        assert not search("newtopic")["data"]["matches"]
        assert not search("deniedcanary")["data"]["matches"]
        assert (docs / "one.md").read_bytes() == b"newfruit"
    finally:
        assert peer.close() == ""


def test_restore_mtime_policy_and_failed_build(setup):
    config, docs, env, db = setup
    worker.refresh(config)
    note = docs / "one.md"
    stamp = note.stat()
    note.write_bytes(b"meadows")
    os.utime(note, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert worker.refresh(config) == "refreshed"
    assert search_vault(VaultPolicy.from_env(env), env["NAVIS_MCP_STATE_DIR"],
                        {"query": "meadows"})["data"]["matches"]
    prior = db.read_bytes()
    note.write_bytes(b"\xff")
    with pytest.raises(VaultAccessError, match="unsupported_encoding"):
        worker.refresh(config)
    assert db.read_bytes() == prior
    note.write_bytes(b"meadows")
    config.write_text(config.read_text().replace("hidden.md", 'hidden.md\\",\\"Documentation/one.md'))
    assert worker.refresh(config) == "refreshed"
    assert b"meadows" not in db.read_bytes()
    note.write_bytes(b"excluded edit")
    assert worker.refresh(config) == "unchanged"


def test_disabled_invalid_or_unsafe_policy_fails_closed(setup):
    config, docs, env, db = setup
    valid = config.read_text()
    for invalid in (valid.replace("search_vault", "read_note"),
                    valid.replace("NAVIS_MCP_ALLOWED_ROOTS", "MISSING"),
                    valid.replace("NAVIS_MCP_ENABLE_JOURNAL_APPEND = \"0\"", 'NAVIS_MCP_ENABLE_JOURNAL_APPEND = "1"'),
                    valid.replace(json.dumps(env["NAVIS_MCP_STATE_DIR"]), json.dumps(str(docs / "private")))):
        config.write_text(invalid)
        with pytest.raises(VaultAccessError):
            worker.refresh(config)
        assert not db.exists() and not (docs / "private").exists()
