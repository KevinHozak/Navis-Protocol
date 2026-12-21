"""Local Library document search. No document path comes from an API request."""
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import time

from services import vault_index as index
from services.knowledge_text import matching_lines
from services.vault_access import (
    VaultAccessError, VaultPolicy, _binary_snapshot, _no_links, _parts, _path_input, _snapshot,
)

MAX_BYTES = 16 * 1024 * 1024
MAX_BATCH = 64 * 1024 * 1024
MAX_FILES = 32


@dataclass(frozen=True)
class Attachment:
    policy: VaultPolicy
    parts: tuple

    @property
    def root(self):
        return self.policy.root

    def resolve(self, raw):
        self.policy.require_root()
        if (_parts(raw) != self.parts or not self.policy.allows(self.parts)
                or self.parts[0].casefold() != "library"
                or Path(self.parts[-1]).suffix.lower() not in (".pdf", ".txt")):
            raise VaultAccessError("not_found")
        path = self.root.joinpath(*self.parts)
        _no_links(path)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            raise VaultAccessError("not_found")
        return path


def approvals(policy, directory):
    state = index._state_directory(policy, directory)
    manifest = state / "documents.json"
    try:
        _no_links(manifest)
        info = manifest.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise ValueError
        with index._open_probe(manifest) as stream:
            data = stream.read(65537)
        if len(data) != info.st_size:
            raise ValueError
    except FileNotFoundError:
        return []
    config = json.loads(data.decode("utf-8-sig"))
    if Path(config["root"]) != policy.root or policy.root.drive.startswith("\\\\"):
        raise ValueError
    items = config["documents"]
    if (not isinstance(items, list) or len(items) > MAX_FILES or any(
            not isinstance(item, dict) or set(item) != {"file", "note"}
            or not all(isinstance(v, str) for v in item.values()) for item in items)):
        raise ValueError
    return items


def parse(data, kind, ocr, deadline):
    if kind == ".txt":
        try:
            text = data.decode("utf-8-sig")
            if "\x00" in text:
                raise ValueError
        except ValueError:
            return {"error": "failed"}
        text = " ".join(text.split())
        state = "text_partial" if len(text) > 500_000 else "text" if text else "no_text"
        return {"total": 1, "pages": [[state, text[:500_000]]]}
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).with_name("document_worker.py")),
             "ocr" if ocr else "text"], input=data, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, check=True, timeout=min(30, max(.01, deadline-time.monotonic())),
            env={k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "TEMP", "TMP"}},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        return {"error": "timeout"}
    except (OSError, subprocess.CalledProcessError, ValueError):
        return {"error": "failed"}


def inspect_source(policy, item, recorded, digests):
    note, path = item["note"], item["file"]
    parts = _parts(_path_input(path))
    if (note not in recorded or note.split("/")[0].casefold() != "library"
            or len(parts) < 2 or "/".join(parts) != path):
        raise VaultAccessError("not_found")
    _, _, digest, info = _snapshot(policy, _path_input(note), opener=index._open_probe)
    if digest != digests[note] or index._metadata(info) != recorded[note]:
        raise VaultAccessError("source_changed")
    _, data, key, info = _binary_snapshot(Attachment(policy, parts), _path_input(path),
                                         MAX_BYTES, opener=index._open_probe)
    return data, (key, index._metadata(info))


def search(db, query):
    terms = re.findall(r"\w+", query)
    if len(terms) > 12 or (query.strip() and not terms):
        raise ValueError
    # Literal tokens only. Show repeated terms for discovery across distinct sources.
    db.execute("CREATE VIRTUAL TABLE vocabulary USING fts5vocab(subjects, 'instance')")
    topics = db.execute("""
        SELECT term, count(DISTINCT source) AS sources FROM vocabulary
        JOIN origins ON origins.rowid=vocabulary.doc
        WHERE length(term) BETWEEN 5 AND 40 AND term NOT GLOB '*[0-9]*'
        GROUP BY term HAVING sources > 1 ORDER BY sources DESC, term LIMIT 12
    """).fetchall()
    if terms:
        rows = db.execute("""
            SELECT source, number, method, snippet(pages, 0, '[', ']', '…', 26)
            FROM pages WHERE pages MATCH ? ORDER BY rank, rowid LIMIT 31
        """, (" AND ".join('"' + term + '"' for term in terms),))
    else:
        rows = db.execute("""
            SELECT source, number, method, substr(content, 1, 240)
            FROM pages WHERE rowid IN (SELECT min(rowid) FROM pages GROUP BY source)
            ORDER BY rowid LIMIT 31
        """)
    hits = [dict(source=s, page=p, method=m, excerpt=e[:500]) for s, p, m, e in rows]
    return {"hits": hits[:30], "more": len(hits) > 30, "topics": topics}


def documents(policy, directory, body, deadline):
    query, ocr = body.get("query", ""), body.get("ocr", False)
    if (not isinstance(query, str) or len(query) > 160 or not isinstance(ocr, bool)
            or set(body) - {"action", "query", "ocr"}):
        raise ValueError
    items = approvals(policy, directory)
    if not items:
        return {"state": "unconfigured"}
    with index.open_generation(policy, directory, deadline) as (_, meta, recorded, digests):
        generation = meta["generation"]
    sources, seen, checks = [], {}, []
    remaining = MAX_BATCH
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("CREATE VIRTUAL TABLE pages USING fts5(content, source UNINDEXED, number UNINDEXED, method UNINDEXED)")
        db.execute("CREATE TABLE origins(source INTEGER)")
        db.execute("CREATE VIRTUAL TABLE subjects USING fts5(content, content='')")
        for item in items:
            index._check(deadline)
            try:
                data, signature = inspect_source(policy, item, recorded, digests)
            except FileNotFoundError:
                sources.append({"status": "missing", "file": item["file"], "note": item["note"]})
                continue
            except (VaultAccessError, OSError) as exc:
                if getattr(exc, "code", "") == "source_changed":
                    raise
                status = "oversize" if getattr(exc, "code", "") == "file_too_large" else "unavailable"
                sources.append({"status": status})
                continue
            remaining -= len(data)
            if remaining < 0:
                return {"state": "limit"}
            checks.append((item, signature))
            source = {"file": item["file"], "note": item["note"]}
            kind = Path(item["file"]).suffix.lower()
            key = (signature[0], kind)
            if key in seen:
                sources.append(dict(source, status="duplicate", original=seen[key]))
                continue
            position = len(sources)
            seen[key] = position
            result = parse(data, kind, ocr, deadline)
            if "error" in result:
                sources.append(dict(source, status=result["error"]))
                continue
            pages = result["pages"]
            counts = Counter()
            for number, (method, text) in enumerate(pages, 1):
                counts[method] += 1
                if text:
                    # Topic discovery uses cleaned text. Literal search keeps the original page.
                    try:
                        subject = " ".join(s for _, _, s in matching_lines(text))
                    except ValueError:
                        subject = ""
                    db.execute("INSERT INTO subjects VALUES(?)", (subject,))
                    db.execute("INSERT INTO origins VALUES(?)", (position,))
                    db.execute("INSERT INTO pages VALUES(?,?,?,?)",
                               (text, position, number if kind == ".pdf" else None, method))
            sources.append(dict(source, status="processed", counts=dict(counts),
                                omitted=result["total"] - len(pages)))
        index._check(deadline)
        db.set_progress_handler(lambda: time.monotonic() >= deadline, 10000)
        response = search(db, query)
    # Never publish results from a revoked, moved, or changed source.
    for item, signature in checks:
        index._check(deadline)
        if inspect_source(policy, item, recorded, digests)[1] != signature:
            raise VaultAccessError("source_changed")
    with index.open_generation(policy, directory, deadline) as (_, meta, _, _):
        if meta["generation"] != generation or approvals(policy, directory) != items:
            raise VaultAccessError("source_changed")
    index._check(deadline)
    return dict(response, state="ready", sources=sources)
