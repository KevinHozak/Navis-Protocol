"""Local, reviewed Journal/Library wikilinks. No MCP mutation tools."""
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import date
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import unquote

from services.combat_completion import atomic_bytes
from services.discovery import Discovery, concepts
from services.knowledge_text import LINK, matching_lines
from services.link_targets import Catalog, anchor_line, destination
from services.vault_access import (
    MAX_FILE_BYTES, VaultAccessError, VaultPolicy, _no_links, _parts, _path_input, _snapshot,
)
from services.vault_index import _check, _inventory, _state_directory, open_generation, search_vault
from services.vault_limits import scan_timeout_seconds
from services.vault_settings import settings

BOM = b"\xef\xbb\xbf"
CONFIG = ".codex/config.toml"


def kind(path):
    if not isinstance(path, str) or "\\" in path or len(path) > 1024:
        return None
    try:
        _parts(_path_input(path))
    except VaultAccessError:
        return None
    if path.startswith("Library/") and path.lower().endswith(".md"):
        return "Library"
    if re.fullmatch(r"Journal/\d{4}/\d{2}/\d{4}-\d\d-\d\d\.md", path):
        try:
            day = date.fromisoformat(Path(path).stem)
        except ValueError:
            return None
        if path == f"Journal/{day.year:04d}/{day.month:02d}/{day}.md":
            return "Journal"
    return None


@dataclass
class Note:
    path: str
    text: str
    digest: str

    def __post_init__(self):
        self.links = set()
        self.windows = []
        lines = self.text.splitlines()
        for number, line, scoring in matching_lines(self.text):
            self.links.update(m[1].strip() for m in LINK.finditer(line))
            for start in range(0, len(scoring), 180):
                sample = lines[number - 1][start:start + 260].strip()
                words = set(concepts(scoring[start:start + 260]))
                if len(words) >= 3:
                    self.windows.append((number, sample, words))
        self.windows = sorted(self.windows, key=lambda w: -len(w[2]))[:48]

    def addition(self, target, catalog):
        name = destination(target)
        if catalog.resolve(self.path, name)[1] != target:
            raise ValueError("Unsafe destination")
        if any(catalog.resolve(self.path, raw)[1] == target for raw in self.links):
            return ""
        newline = "\r\n" if "\r\n" in self.text else "\n"
        prefix = "" if self.text.endswith(newline * 2) else newline if self.text.endswith(newline) else newline * 2
        return f"{prefix}- [[{name}]]{newline}"

    def original(self):
        raw = self.text.encode("utf8")
        if sha256(raw).hexdigest() != self.digest:
            raw = BOM + raw
        if sha256(raw).hexdigest() != self.digest:
            raise ValueError("Encoding changed")
        return raw


def assess_match(policy, source, catalog, line, match, row, lookup):
    """Shared candidate checks. A health assessment never authorizes a write."""
    raw, status = match[1], row["kind"]
    if (raw != raw.strip() or "[[" in match[0][2:] or line[max(0, match.start() - 1):match.start()] == "["
            or line[match.end():].startswith("]")):
        return
    if status != "unresolved" or (match.start() and line[match.start() - 1] in "!\\"):
        return
    name, separator, anchor = raw.partition("#")
    old = unquote(name)
    if not old.lower().endswith(".md"):
        old += ".md"
    if not kind(old) or not policy.allows(_parts(_path_input(old))):
        return
    candidates = catalog.titles.get(Path(old).stem.casefold(), ())
    if len(candidates) > 1:
        row["kind"] = "ambiguous"
        return
    if not candidates or candidates[0] == source.path or not kind(candidates[0]):
        return
    target = candidates[0]
    replacement = destination(target) + separator + anchor
    if catalog.resolve(source.path, replacement) != ("resolved", target):
        return
    note = lookup(policy, target)
    if separator and (not anchor or anchor_line(note.text, replacement) is None):
        return
    after = "[[" + replacement + match[0][match.end(1) - match.start():]
    row.update(target=target, after=after, source_digest=source.digest, target_digest=note.digest,
               context=line[max(0, match.start() - 60):match.end() + 60])


def repair_previews(policy, source, catalog, *, line_number=None, deadline=None):
    """Preview moved absolute links against a catalog of currently visible notes."""
    if not catalog.unique(source.path):
        raise ValueError("Source must be unique")
    lines = source.text.splitlines()
    rows = []
    for number, prose, _ in matching_lines(source.text):
        if deadline is not None:
            _check(deadline)
        if line_number is not None and number != line_number:
            continue
        line = lines[number - 1]
        for match in LINK.finditer(prose):
            if len(rows) >= 32 or len(match[0]) > 4096:
                raise VaultAccessError("inventory_limit_exceeded")
            if line[match.start():match.end()] != match[0]:
                continue
            raw = match[1]
            status, _ = catalog.resolve(source.path, raw)
            if status == "resolved":
                continue
            row = {"source": source.path, "line": number, "column": match.start() + 1, "kind": status, "before": match[0]}
            rows.append(row)
            assess_match(policy, source, catalog, line, match, row, read)
    return rows


def read(policy, path):
    if not kind(path):
        raise ValueError("Invalid note")
    relative, text, digest, _ = _snapshot(policy, _path_input(path))
    if relative != path:
        raise ValueError("Noncanonical note")
    return Note(path, text, digest)


def proposal(left, right, catalog):
    if (kind(left.path) == kind(right.path) or not catalog.unique(left.path)
            or not catalog.unique(right.path)):
        return None
    best = 2
    pair = None
    for a in left.windows:
        for b in right.windows:
            shared = a[2] & b[2]
            if len(shared) > best:
                best = len(shared)
                pair = {
                    "date": Path(left.path if kind(left.path) == "Journal" else right.path).stem,
                    "topics": sorted(shared)[:8],
                    "notes": [{"path": note.path, "digest": note.digest, "line": window[0],
                               "excerpt": window[1], "append": note.addition(other.path, catalog)}
                              for note, other, window in ((left, right, a), (right, left, b))],
                }
    return pair


class Candidates(Discovery):
    def __init__(self, source):
        self.note = source
        super().__init__(source.path, "", source.digest, keys=(key for w in source.windows for key in sorted(w[2])))
        self.pairs = []
        self.catalog = None

    def includes(self, relative):
        return bool(kind(relative)) and kind(relative) != kind(self.note.path)

    def consider(self, path, text, digest, deadline, files):
        _check(deadline)
        try:
            if self.catalog is None:
                self.catalog = Catalog(files)
            pair = proposal(self.note, Note(path, text, digest), self.catalog)
        except ValueError:
            return
        if pair and any(n["append"] for n in pair["notes"]):
            self.pairs.append(pair)

    def results(self):
        ranked = sorted(self.pairs, key=lambda pair: -len(pair["topics"]))[:5]
        for pair in ranked:
            pair["ambiguous"] = any(len(self.catalog.titles[Path(n["path"]).stem.casefold()]) > 1
                                    for n in pair["notes"])
        return ranked


def verify(policy, env, expected):
    if settings(Path.home() / CONFIG) != env:
        raise ValueError("Access changed")
    for path, digest in expected.items():
        if _snapshot(policy, _path_input(path))[2] != digest:
            raise VaultAccessError("source_changed")


@contextmanager
def review_lock(policy, env):
    # Serialize web and native approvals without keeping note content in the lock.
    state = _state_directory(policy, env["NAVIS_MCP_STATE_DIR"])
    lock = state / "wikilinks.lock.db"
    if lock.exists() or lock.is_symlink():
        _no_links(lock)
    with closing(sqlite3.connect(lock, timeout=2)) as db:
        db.execute("BEGIN IMMEDIATE")
        yield


def repair(policy, env, body, deadline):
    """Reconstruct one line from the current generation. Never trust client edits."""
    source, number = body["source"], body["line"]
    if not kind(source) or not isinstance(number, int) or isinstance(number, bool) or number < 1:
        return {"state": "invalid"}
    state = env["NAVIS_MCP_STATE_DIR"]
    scoped = replace(policy, allowed=tuple(p for p in policy.allowed if p[0].casefold() in ("library", "journal")))
    with open_generation(policy, state, deadline) as (_, meta, recorded, digests):
        if body.get("generation") != meta["generation"] or source not in recorded:
            return {"state": "stale"}
        expected = {p: info for p, info in recorded.items() if p.split("/")[0].casefold() in ("library", "journal")}
    files, coverage = _inventory(scoped, deadline)
    if files != expected or coverage["missing_roots"]:
        return {"state": "stale"}
    note = read(scoped, source)
    if note.digest != digests[source]:
        return {"state": "stale"}
    rows = repair_previews(scoped, note, Catalog(files), line_number=number, deadline=deadline)
    checked = {source: note.digest}
    for row in rows:
        if "target" in row:
            if digests.get(row["target"]) != row["target_digest"]:
                return {"state": "stale"}
            checked[row["target"]] = row["target_digest"]
    if _inventory(scoped, deadline) != (files, coverage):
        return {"state": "changed"}
    with open_generation(policy, state, deadline) as (_, current, _, _):
        if current["generation"] != meta["generation"]:
            return {"state": "stale"}
    verify(scoped, env, checked)
    if body["action"] == "repair-preview":
        return {"state": "ready", "rows": rows}
    accepted = body["accepted"]
    positions = (accepted.get("column"), accepted.get("line"))
    if any(isinstance(value, bool) or not isinstance(value, int) for value in positions):
        return {"state": "changed"}
    selected = next((r for r in rows if "after" in r and r == accepted), None)
    if selected is None:
        return {"state": "changed"}
    lines = note.text.splitlines(keepends=True)
    line = lines[number - 1]
    start = selected["column"] - 1
    end = start + len(selected["before"])
    if line[start:end] != selected["before"]:
        return {"state": "changed"}
    lines[number - 1] = line[:start] + selected["after"] + line[end:]
    original = note.original()
    updated = (BOM if original.startswith(BOM) else b"") + "".join(lines).encode("utf8")
    if len(updated) > MAX_FILE_BYTES:
        return {"state": "limit"}
    _check(deadline)
    return write_review(scoped, env, checked, [(source, original, updated)])


def apply_pair(policy, env, body):
    with review_lock(policy, env):
        accepted = body["accepted"]
        a, b = accepted
        if a["path"] != body["source"]:
            return {"state": "changed"}
        notes = [read(policy, a["path"]), read(policy, b["path"])]
        files, _ = _inventory(policy, time.monotonic() + scan_timeout_seconds(env))
        current = proposal(*notes, Catalog(files))
        if current and not any(n["append"] for n in current["notes"]):
            return {"state": "linked"}
        if not current or current["notes"] != accepted:
            return {"state": "changed"}
        expected = {n.path: n.digest for n in notes}
        changes = []
        for note, spec in zip(notes, current["notes"]):
            if spec["append"]:
                original = note.original()
                updated = original + spec["append"].encode("utf8")
                if len(updated) > MAX_FILE_BYTES:
                    return {"state": "unavailable"}
                changes.append((note.path, original, updated))
        return write_review(policy, env, expected, changes)


def write_review(policy, env, expected, changes):
    written = []
    try:
        for path, original, updated in changes:
            verify(policy, env, expected)
            atomic_bytes(policy.resolve(_path_input(path)), updated)
            expected[path] = sha256(updated).hexdigest()
            written.append((path, original))
        verify(policy, env, expected)
    except (OSError, ValueError, VaultAccessError, KeyError, TypeError):
        # Do not overwrite a concurrent edit or touch a now-excluded file.
        for path, original in reversed(written):
            try:
                verify(policy, env, {path: expected[path]})
                atomic_bytes(policy.resolve(_path_input(path)), original)
            except (OSError, ValueError, VaultAccessError, KeyError, TypeError):
                return {"state": "partial"}
        return {"state": "skipped"}
    return {"state": "saved"}


def wikilinks(root, body):
    try:
        env = settings(Path.home() / CONFIG)
        if Path(root) != Path(env["NAVIS_ROOT"]):
            return {"state": "unavailable"}
        policy = VaultPolicy.from_env(env)
        deadline = time.monotonic() + scan_timeout_seconds(env)
        action = body["action"]
        if action in ("history-preview", "history-apply"):
            from services.enrichment import enrich
            return enrich(policy, env, body)
        if action == "repair-preview":
            return repair(policy, env, body, deadline)
        if action == "repair-apply":
            if body.get("approved") is not True or not isinstance(body.get("accepted"), dict):
                return {"state": "invalid"}
            with review_lock(policy, env):
                return repair(policy, env, body, deadline)
        if action == "apply":
            return apply_pair(policy, env, body)
        source = read(policy, body["source"])
        if action == "open":
            raw = body["target"]
            if raw not in source.links:
                return {"state": "unavailable"}
            files, _ = _inventory(policy, deadline)
            catalog = Catalog(files)
            status, path = catalog.resolve(source.path, raw)
            if status != "resolved" or not catalog.unique(source.path):
                return {"state": "unavailable"}
            target = read(policy, path)
            verify(policy, env, {source.path: source.digest, target.path: target.digest})
            response = {"state": "opened", "path": path, "text": target.text}
            if "#" in raw:
                response["line"] = anchor_line(target.text, raw)
            return response
        if action != "preview":
            return {"state": "unavailable"}
        strategy = Candidates(source)
        pairs = search_vault(policy, env["NAVIS_MCP_STATE_DIR"], {"limit": 20},
                             deadline=deadline, discovery=strategy) if strategy.query else []
        verify(policy, env, {source.path: source.digest})
        return {"state": "ready" if pairs else "empty", "pairs": pairs}
    except VaultAccessError as exc:
        if exc.code in ("deadline_exceeded", "inventory_limit_exceeded"):
            return {"state": "limit"}
        if exc.code == "index_stale":
            return {"state": "stale"}
        return {"state": "changed" if exc.code == "source_changed" else "unavailable"}
    except (KeyError, TypeError, ValueError, OSError, AttributeError, sqlite3.Error):
        return {"state": "unavailable"}
