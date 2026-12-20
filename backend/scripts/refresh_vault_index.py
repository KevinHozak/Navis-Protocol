"""User-level maintenance for the Codex read-only Vault index. No MCP endpoints."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import stat
import sys
import time
import tomllib

BACKEND = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(BACKEND))

from services import vault_index as index
from services.vault_access import VaultAccessError, VaultPolicy
from services.vault_limits import scan_timeout_seconds


def settings(config):
    # Never execute commands from TOML or inherit a different process's Vault defaults.
    with config.open("rb") as stream:
        server = tomllib.load(stream)["mcp_servers"]["navis_vault_readonly"]
    env = server["env"]
    if (server.get("enabled", True) is not True
            or "search_vault" not in server.get("enabled_tools", ())
            or "search_vault" in server.get("disabled_tools", ())
            or server.get("env_vars")
            or server.get("args") != [str(BACKEND / "navis_vault_mcp.py")]
            or env.get("NAVIS_MCP_ENABLE_JOURNAL_APPEND", "0") != "0"
            or not env.get("NAVIS_MCP_ALLOWED_ROOTS")):
        raise VaultAccessError("invalid_configuration")
    return {key: env[key] for key in (
        "NAVIS_ROOT", "NAVIS_MCP_TIMEZONE", "NAVIS_MCP_ALLOWED_ROOTS", "NAVIS_MCP_DENIED_PATHS",
        "NAVIS_MCP_STATE_DIR", "NAVIS_MCP_SCAN_TIMEOUT_SECONDS") if key in env}


def unchanged(policy, state, deadline):
    """Check normal edits and same-size replacements with restored mtimes."""
    target = state / "vault-index.db"
    try:
        info = target.lstat()
    except FileNotFoundError:
        return False
    index._no_links(target)
    if not stat.S_ISREG(info.st_mode) or info.st_size > index.MAX_DB_BYTES:
        raise VaultAccessError("index_unavailable")
    try:
        with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
            metadata = db.execute("SELECT value FROM metadata LIMIT 2").fetchall()
            if len(metadata) != 1:
                return False
            meta = json.loads(metadata[0][0])
            if (not isinstance(meta, dict) or meta.get("schema") != index.SCHEMA
                    or meta.get("policy") != index._fingerprint(policy)):
                return False
            rows = db.execute(
                "SELECT path,size,modified,device,inode,digest FROM files LIMIT ?", (index.MAX_NOTES + 1,)
            ).fetchall()
            if len(rows) > index.MAX_NOTES:
                return False
    except (sqlite3.DatabaseError, ValueError, TypeError):
        index._check(deadline)
        return False
    files, coverage = index._inventory(policy, deadline)
    if (len(files) != len(rows) or coverage["missing_roots"] != meta.get("missing_roots")
            or files != {row[0]: row[1:5] for row in rows}):
        return False

    def matches(row):
        index._check(deadline)
        _, _, digest, info = index._snapshot(policy, index._path_input(row[0]), opener=index._open_probe)
        return digest == row[5] and index._metadata(info) == row[1:5]

    return all(index._parallel(matches, rows, deadline))


def refresh(config):
    env = settings(config)
    policy = VaultPolicy.from_env(env)
    directory = env.get("NAVIS_MCP_STATE_DIR")
    budget = scan_timeout_seconds(env)
    state = index._state_directory(policy, directory, create=True)
    if unchanged(policy, state, time.monotonic() + budget):
        return "unchanged"
    if settings(config) != env:
        raise VaultAccessError("source_changed")
    index.rebuild_index(policy, directory, deadline=time.monotonic() + budget)
    return "refreshed"


def main():
    try:
        if len(sys.argv) != 1:
            raise VaultAccessError("invalid_configuration")
        result = refresh(Path.home() / ".codex" / "config.toml")
    except VaultAccessError as exc:
        result = exc.code
    except Exception:
        result = "refresh_failed"
    if sys.stdout is not None:
        print(result)
    return 0 if result in ("unchanged", "refreshed") else 1


if __name__ == "__main__":
    sys.exit(main())
