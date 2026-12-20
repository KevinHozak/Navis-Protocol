"""Review a bounded page of existing notes. No stored approvals or model calls."""
from dataclasses import replace
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import time
from zoneinfo import ZoneInfo

from services import vault_index as index
from services import wikilinks as links
from services.area_tags import analyze, append_tags, rank
from services.vault_access import MAX_FILE_BYTES, VaultAccessError
from services.vault_limits import scan_timeout_seconds

PAGE = 5


def page(files, filters, timezone):
    folder = filters.get("folder", "")
    query = filters.get("query", "").strip().casefold()
    start = date.fromisoformat(filters.get("start") or "0001-01-01")
    end = date.fromisoformat(filters.get("end") or "9999-12-31")
    after = filters.get("after", "")
    if folder not in ("", "Journal", "Library") or start > end or not isinstance(after, str):
        raise ValueError("Invalid filters")
    matches = []
    for path in sorted(files):
        kind = links.kind(path)
        if not kind or (folder and folder != kind) or query not in path.casefold():
            continue
        day = (date.fromisoformat(Path(path).stem) if kind == "Journal" else
               datetime.fromtimestamp(files[path][1] / 1e9, timezone).date())
        if start <= day <= end:
            matches.append((path, day.isoformat()))
    remaining = [row for row in matches if row[0] > after]
    return remaining[:PAGE], len(matches), len(remaining) > PAGE


def identify(option):
    # Bind the selection to displayed evidence and exact source versions.
    return sha256(json.dumps(option, sort_keys=True).encode()).hexdigest()


def preview(policy, env, filters):
    deadline = time.monotonic() + scan_timeout_seconds(env)
    roots = tuple(p for p in policy.allowed if p[0].casefold() in ("journal", "library"))
    if not roots:
        raise VaultAccessError("not_found")
    scoped = replace(policy, allowed=roots)
    files, coverage = index._inventory(scoped, deadline)
    rows, total, more = page(files, filters, ZoneInfo(policy.timezone))
    notes, options, skipped, seen = {}, [], set(), set()
    ambiguous = links.duplicate_titles(files)

    def load(path):
        index._check(deadline)
        if path not in files:
            raise VaultAccessError("source_changed")
        if path not in notes:
            note = links.read(scoped, path)
            if note.digest != digests[path]:
                raise VaultAccessError("source_changed")
            notes[path] = note
        return notes[path]

    with index.open_generation(policy, env["NAVIS_MCP_STATE_DIR"], deadline) as (db, meta, recorded, digests):
        expected = {p: info for p, info in recorded.items() if p.split("/", 1)[0].casefold() in ("journal", "library")}
        if files != expected:
            raise VaultAccessError("index_stale")
        for path, _ in rows:
            try:
                source = load(path)
                tags, words = analyze(source.text)
            except ValueError:
                skipped.add(path)
                continue
            suggestions, _ = rank(words, tags, (), path)
            for tag in suggestions:
                options.append({"tag": tag["tag"], "topics": tag["topics"],
                                "notes": [{"path": path, "digest": source.digest}]})
            strategy = links.Candidates(source)
            if not strategy.query:
                continue
            db.create_function("eligible_pair", 1, lambda p: int(p in files and strategy.includes(p)))
            candidates = db.execute("SELECT path FROM notes WHERE notes MATCH ? AND eligible_pair(path) "
                                    "ORDER BY rank, path LIMIT 20", (strategy.query,)).fetchall()
            pairs = []
            for (target,) in candidates:
                key = tuple(sorted((path, target)))
                if key in seen:
                    continue
                try:
                    pair = links.proposal(source, load(target), ambiguous)
                except ValueError:
                    continue
                if pair:
                    for item, other in zip(pair["notes"], reversed(pair["notes"])):
                        name = other["path"][:-3].casefold()
                        existing = {link.casefold().removesuffix(".md") for link in notes[item["path"]].links}
                        short = Path(name).name
                        if name in existing or (short in existing and short not in ambiguous):
                            item["append"] = ""
                if pair and any(n["append"] for n in pair["notes"]):
                    pairs.append((key, pair))
            for key, pair in sorted(pairs, key=lambda item: -len(item[1]["topics"]))[:3]:
                seen.add(key)
                options.append(pair)
    index._check(deadline)
    links.verify(policy, env, {p: n.digest for p, n in notes.items()})
    for option in options:
        option["id"] = identify(option)
    return {"state": "ready", "total": total, "more": more, "indexedAt": meta["indexed_at"],
            "scope": ["/".join(p) for p in roots], "missing": bool(coverage["missing_roots"]),
            "rows": [{"path": p, "date": day, "skipped": p in skipped} for p, day in rows],
            "options": options}, notes


def apply(policy, env, options, notes, selected):
    if (not isinstance(selected, list) or not 1 <= len(selected) <= PAGE * 6
            or not all(isinstance(key, str) for key in selected)):
        return {"state": "invalid"}
    approved = [option for option in options if option["id"] in selected]
    if len(approved) != len(selected):
        return {"state": "changed"}
    expected, tags, additions = {}, {}, {}
    for option in approved:
        for item in option["notes"]:
            path = item["path"]
            expected[path] = item["digest"]
            if "tag" in option:
                tags.setdefault(path, []).append(option["tag"])
            elif item["append"]:
                additions.setdefault(path, []).append(item["append"])
    changes = []
    for path in sorted(tags.keys() | additions.keys()):
        note = notes[path]
        original = note.original()
        updated = append_tags(note.text, note.digest, tags[path]) if path in tags else original
        updated += "".join(additions.get(path, [])).encode("utf8")
        if len(updated) > MAX_FILE_BYTES:
            return {"state": "limit"}
        if path in tags and not set(tags[path]) <= analyze(updated.decode("utf-8-sig"))[0]:
            return {"state": "invalid"}
        changes.append((path, original, updated))
    result = links.write_review(policy, env, expected, changes)
    if result["state"] == "saved":
        result["files"] = [path for path, _, _ in changes]
        result["count"] = len(approved)
    return result


def enrich(policy, env, body):
    filters = body.get("filters", {})
    if body["action"] == "history-preview":
        return preview(policy, env, filters)[0]
    if body["action"] != "history-apply":
        return {"state": "invalid"}
    # Regenerate the batch under the same lock as single-pair approvals. Never
    # write paths, link text or tags supplied by the client.
    with links.review_lock(policy, env):
        report, notes = preview(policy, env, filters)
        return apply(policy, env, report["options"], notes, body["selected"])
