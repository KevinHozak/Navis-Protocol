"""Local-only, attachment review using file metadata and indexed notes. Never create approvals."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

from services import documents as docs, vault_index as index
from services.vault_access import VaultAccessError, VaultPolicy, _parts, _path_input, _snapshot
from services.vault_limits import scan_timeout_seconds
from services.vault_settings import settings
from services.wikilinks import CONFIG


def preview(paths):
    if not isinstance(paths, list) or not 1 <= len(paths) <= docs.MAX_FILES:
        raise ValueError
    config = Path.home() / CONFIG
    env = settings(config)
    policy = VaultPolicy.from_env(env)
    if policy.root.drive.startswith("\\\\"):
        raise ValueError
    deadline = time.monotonic() + scan_timeout_seconds(env)
    with index.open_generation(policy, env["NAVIS_MCP_STATE_DIR"], deadline) as generation:
        _, meta, recorded, digests = generation
    notes = {}
    for note in sorted(recorded):
        if note.casefold().startswith("library/") and note.lower().endswith(".md"):
            notes.setdefault(Path(note).stem.casefold(), []).append(note)
    rows, seen = [], {}
    for number, path in enumerate(paths, 1):
        index._check(deadline)
        try:
            if not isinstance(path, str):
                raise ValueError
            raw = _path_input(path)
            parts = _parts(raw)
            if len(parts) < 2 or "/".join(parts) != path:
                raise ValueError
            file = docs.Attachment(policy, parts).resolve(raw)
            if file.lstat().st_size > docs.MAX_BYTES:
                rows.append({"status": "oversize"})
                continue
        except FileNotFoundError:
            rows.append({"status": "missing_file"})
            continue
        except (VaultAccessError, ValueError, OSError):
            rows.append({"status": "unavailable"})
            continue
        key = os.path.normcase(path)
        if key in seen:
            rows.append({"status": "duplicate", "first": seen[key]})
            continue
        seen[key] = number
        matches = notes.get(file.stem.casefold(), [])
        for note in matches:
            index._check(deadline)
            _, _, digest, info = _snapshot(policy, _path_input(note), opener=index._open_probe)
            if digest != digests[note] or index._metadata(info) != recorded[note]:
                raise VaultAccessError("source_changed")
        status = "missing_note" if not matches else "candidate" if len(matches) == 1 else "ambiguous"
        rows.append({"file": path, "notes": matches, "status": status})
    with index.open_generation(policy, env["NAVIS_MCP_STATE_DIR"], deadline) as current:
        if current[1]["generation"] != meta["generation"]:
            raise VaultAccessError("source_changed")
    if settings(config) != env:
        raise VaultAccessError("source_changed")
    policy.require_root()
    index._check(deadline)
    return rows


if __name__ == "__main__":
    try:
        data = sys.stdin.buffer.read(65537)
        if len(data) > 65536:
            raise ValueError
        print(json.dumps(preview(json.loads(data)), indent=2))
    except (ValueError, OSError, KeyError, TypeError, RecursionError, VaultAccessError, sqlite3.Error):
        sys.exit("Preview unavailable. Check the selection, scope and index.")
