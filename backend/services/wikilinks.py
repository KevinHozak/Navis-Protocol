"""Local, reviewed Journal/Library wikilinks. No MCP mutation tools."""
from collections import Counter
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
import time

from services.combat_completion import atomic_bytes
from services.discovery import Discovery, concepts
from services.vault_access import (
    MAX_FILE_BYTES, VaultAccessError, VaultPolicy, _no_links, _path_input, _snapshot,
)
from services.vault_index import _check, _inventory, _state_directory, search_vault
from services.vault_limits import scan_timeout_seconds
from services.vault_settings import settings

LINK = re.compile(r"(?<!!)\[\[([^\]\r\n|#]+)(?:#[^\]|\r\n]*)?(?:\|[^\]\r\n]*)?\]\]")
BOM = b"\xef\xbb\xbf"
CONFIG = ".codex/config.toml"


def kind(path):
    # Only paths representable unambiguously in both Markdown and the app.
    if not isinstance(path, str) or re.search(r"[\[\]#|%?\\\r\n]", path):
        return None
    if path.startswith("Library/") and path.endswith(".md"):
        return "Library"
    if re.fullmatch(r"Journal/\d{4}/\d{2}/\d{4}-\d\d-\d\d\.md", path):
        try:
            day = date.fromisoformat(Path(path).stem)
        except ValueError:
            return None
        if path == f"Journal/{day.year:04d}/{day.month:02d}/{day}.md":
            return "Journal"
    return None


def prose(text):
    """Ignore front matter, fenced examples and inline code."""
    lines = text.splitlines()
    metadata = bool(lines and lines[0].strip() == "---")
    fence = None
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if metadata:
            if number > 1 and stripped in ("---", "..."):
                metadata = False
            continue
        if fence:
            if stripped.startswith(fence) and not stripped.strip(fence[0]):
                fence = None
            continue
        marker = re.match(r"^(\x60{3,}|~{3,})", stripped)
        if marker:
            fence = marker[1]
        elif not line.startswith(("    ", "\t")):
            yield number, re.sub(r"\x60+[^\x60]*\x60+", "", line)
    if metadata or fence:
        raise ValueError("Unclosed Markdown block")


@dataclass
class Note:
    path: str
    text: str
    digest: str

    def __post_init__(self):
        self.links = set()
        self.windows = []
        for number, line in prose(self.text):
            self.links.update(m[1].strip().removesuffix(".md") for m in LINK.finditer(line))
            line = LINK.sub("", line)
            for start in range(0, len(line), 180):
                sample = line[start:start + 260].strip()
                words = set(concepts(sample))
                if len(words) >= 3:
                    self.windows.append((number, sample, words))
        self.windows = sorted(self.windows, key=lambda w: -len(w[2]))[:48]

    def addition(self, target, ambiguous):
        name = target.removesuffix(".md")
        if name in self.links or (Path(name).name in self.links and Path(name).name.casefold() not in ambiguous):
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


def read(policy, path):
    if not kind(path):
        raise ValueError("Invalid note")
    relative, text, digest, _ = _snapshot(policy, _path_input(path))
    if relative != path:
        raise ValueError("Noncanonical note")
    return Note(path, text, digest)


def duplicate_titles(files):
    counts = Counter(Path(p).stem.casefold() for p in files if kind(p))
    return {title for title, count in counts.items() if count > 1}


def proposal(left, right, ambiguous):
    if kind(left.path) == kind(right.path):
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
                               "excerpt": window[1], "append": note.addition(other.path, ambiguous)}
                              for note, other, window in ((left, right, a), (right, left, b))],
                }
    return pair


class Candidates(Discovery):
    def __init__(self, source):
        self.note = source
        super().__init__(source.path, " ".join(w[1] for w in source.windows), source.digest)
        self.pairs = []
        self.ambiguous = None

    def includes(self, relative):
        return bool(kind(relative)) and kind(relative) != kind(self.note.path)

    def consider(self, path, text, digest, deadline, files):
        _check(deadline)
        try:
            if self.ambiguous is None:
                self.ambiguous = duplicate_titles(files)
            pair = proposal(self.note, Note(path, text, digest), self.ambiguous)
        except ValueError:
            return
        if pair and any(n["append"] for n in pair["notes"]):
            self.pairs.append(pair)

    def results(self):
        ranked = sorted(self.pairs, key=lambda pair: -len(pair["topics"]))[:5]
        for pair in ranked:
            pair["ambiguous"] = any(Path(n["path"]).stem.casefold() in self.ambiguous for n in pair["notes"])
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


def apply_pair(policy, env, body):
    with review_lock(policy, env):
        accepted = body["accepted"]
        a, b = accepted
        if a["path"] != body["source"]:
            return {"state": "changed"}
        notes = [read(policy, a["path"]), read(policy, b["path"])]
        ambiguous = set()
        if any(Path(other.path).stem in note.links for note, other in (notes, notes[::-1])):
            files, _ = _inventory(policy, time.monotonic() + scan_timeout_seconds(env))
            ambiguous = duplicate_titles(files)
        current = proposal(*notes, ambiguous)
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
        if action == "apply":
            return apply_pair(policy, env, body)
        source = read(policy, body["source"])
        if action == "open":
            name = body["target"].removesuffix(".md")
            if name not in source.links:
                return {"state": "unavailable"}
            if "/" not in name:
                files, _ = _inventory(policy, deadline)
                paths = [p for p in files if kind(p) and Path(p).stem.casefold() == name.casefold()]
                if len(paths) != 1:
                    return {"state": "unavailable"}
                path = paths[0]
            else:
                path = name + ".md"
            if kind(path) == kind(source.path):
                return {"state": "unavailable"}
            target = read(policy, path)
            verify(policy, env, {source.path: source.digest, target.path: target.digest})
            return {"state": "opened", "path": path, "text": target.text}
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
