"""User-level maintenance for the Codex read-only Vault index. No MCP endpoints."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import stat
import sys
import time

BACKEND = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(BACKEND))

from services import vault_index as index
from services.vault_access import VaultAccessError, VaultPolicy
from services.vault_limits import scan_timeout_seconds
from services.vault_settings import settings as read_settings


def settings(config):
    return read_settings(config, backend=BACKEND)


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
                    or meta.get("features") != index.FEATURE_VERSION
                    or meta.get("policy") != index._fingerprint(policy)):
                return False
            rows = db.execute(
                "SELECT path,size,modified,device,inode,digest FROM files LIMIT ?", (index.MAX_NOTES + 1,)
            ).fetchall()
            if len(rows) > index.MAX_NOTES:
                return False
            from services.semantic import configuration
            config = configuration(policy, state, index.FEATURE_VERSION)
            pilot = meta.get("semantic", {})
            if not isinstance(pilot, dict) or pilot.get("key") != (config[0] if config else None):
                return False
            wanted = {r[0]: r[5] for r in rows if index._knowledge_path(r[0])}
            if index.feature_rows(db, meta, wanted, deadline).keys() != wanted.keys():
                return False
    except (sqlite3.DatabaseError, ValueError, TypeError):
        index._check(deadline)
        return False
    documents = {}
    files, coverage = index._inventory(policy, deadline, capture=documents)
    if (len(files) != len(rows) or coverage["missing_roots"] != meta.get("missing_roots")
            or files != {row[0]: row[1:5] for row in rows}):
        return False

    return all(documents[row[0]][1] == row[5] for row in rows)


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
