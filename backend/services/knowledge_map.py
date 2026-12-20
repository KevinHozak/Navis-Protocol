"""Read-only, request-scoped Journal and Library topic graph."""
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
import re
import sqlite3
import time
from zoneinfo import ZoneInfo

from services import vault_index as index
from services.area_tags import INLINE, analyze
from services.discovery import concepts
from services.vault_access import VaultAccessError, VaultPolicy, _path_input, _snapshot
from services.vault_limits import scan_timeout_seconds
from services.vault_settings import settings
from services.wikilinks import CONFIG, LINK, prose

ROOTS = ("journal", "library")
COMMON = set("note journal library daily entry section review reviewed findings practical application "
             "source selected references uncertainty disagreements https http www com sha".split())


def features(text):
    # Avoid interpreting link destinations, front matter, or code as shared subjects.
    words, links = Counter(), set()
    try:
        tags = analyze(text)[0] if "area/" in text.lower() else set()
        references = False
        for _, line in prose(text):
            if line.strip() == "## Selected source references":
                references = True
            links.update(m[1].strip().removesuffix(".md").casefold() for m in LINK.finditer(line))
            if references:
                continue
            visible = INLINE.sub("", LINK.sub("", line))
            words.update(concepts(re.sub(r"https?://\S+", "", visible)))
    except ValueError:
        # An unclosed fence must not make the note or its existence disappear.
        return [], [], []
    for word in COMMON:
        words.pop(word, None)
    return [word for word, _ in words.most_common(48)], sorted(links), sorted(tags)


def note_date(path, info, tz):
    if path.casefold().startswith("journal/"):
        try:
            return date.fromisoformat(Path(path).stem).isoformat()
        except ValueError:
            pass
    return datetime.fromtimestamp(info.st_mtime, tz).date().isoformat()


def graph(nodes, terms, targets, deadline):
    """Sparse overlap scoring. Bound postings instead of comparing every note pair."""
    names, postings = defaultdict(set), defaultdict(list)
    for i, node in enumerate(nodes):
        path = node["path"][:-3].casefold()
        names[path].add(i)
        names[path.rsplit("/", 1)[-1]].add(i)
        for word in terms[i]:
            postings[word].append(i)

    pairs = {}
    for i, links in enumerate(targets):
        index._check(deadline)
        for name in links:
            matches = names.get(name, ())
            if len(matches) != 1:
                continue
            j = next(iter(matches))
            if i != j:
                key = tuple(sorted((i, j)))
                directions = pairs.setdefault(key, [])
                if i not in directions:
                    directions.append(i)
                if len(pairs) > 100000:
                    raise VaultAccessError("inventory_limit_exceeded")

    # Suppress boilerplate. Keep at most three closest neighbors per source.
    ceiling = min(64, max(4, len(nodes) // 5))
    salient = [{word for word in row if 1 < len(postings[word]) <= ceiling} for row in terms]
    for i, words in enumerate(salient):
        index._check(deadline)
        votes = Counter(j for word in words for j in postings[word] if i != j)
        best = []
        for j, shared in votes.items():
            similarity = 2 * shared / (len(words) + len(salient[j]))
            if shared >= 2 and similarity >= 0.2:
                best.append((-similarity, -shared, j))
        for _, _, j in sorted(best)[:3]:
            pairs.setdefault(tuple(sorted((i, j))), [])

    # Merge the strongest similarities first. Explicit links can span clusters.
    parent = list(range(len(nodes)))
    sizes = [1] * len(nodes)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    edges = []
    for (a, b), directions in pairs.items():
        shared = sorted(salient[a] & salient[b], key=lambda w: (len(postings[w]), w))
        edges.append({"a": a, "b": b, "topics": shared[:5], "linkedFrom": directions})
    edges.sort(key=lambda e: (-len(e["topics"]), e["a"], e["b"]))
    for edge in edges:
        a, b = find(edge["a"]), find(edge["b"])
        if len(edge["topics"]) >= 2 and a != b and min(sizes[a], sizes[b]) == 1 and sizes[a] + sizes[b] <= 48:
            parent[b] = a
            sizes[a] += sizes[b]

    labels = defaultdict(Counter)
    for i, node in enumerate(nodes):
        group = find(i)
        node["group"] = group if sizes[group] > 1 else -1
        if sizes[group] > 1:
            labels[group].update(sorted(salient[i]))
    clusters = {str(group): [word for word, _ in counts.most_common(2)] for group, counts in labels.items()}
    index._check(deadline)
    return {"nodes": nodes, "edges": edges, "clusters": clusters}


def knowledge_map(root, body):
    try:
        env = settings(Path.home() / CONFIG)
        if Path(root) != Path(env["NAVIS_ROOT"]):
            return {"state": "unavailable"}
        policy = VaultPolicy.from_env(env)
        allowed = tuple(scope for scope in policy.allowed if scope[0].casefold() in ROOTS)
        if not allowed:
            return {"state": "unavailable"}
        scoped = replace(policy, allowed=allowed)
        deadline = time.monotonic() + scan_timeout_seconds(env)
        tz = ZoneInfo(policy.timezone)
        action = body.get("action")
        if action not in ("map", "read"):
            return {"state": "unavailable"}
        with index.open_generation(policy, env["NAVIS_MCP_STATE_DIR"], deadline) as (_, meta, recorded, digests):
            expected = {p: data for p, data in recorded.items() if p.split("/", 1)[0].casefold() in ROOTS}

        def snapshot(path):
            index._check(deadline)
            if not isinstance(path, str) or path not in expected:
                raise VaultAccessError("not_found")
            relative, text, digest, info = _snapshot(scoped, _path_input(path), opener=index._open_probe)
            if relative != path or digest != digests[path] or index._metadata(info) != expected[path]:
                raise VaultAccessError("source_changed")
            return text, info

        if action == "read":
            if body.get("generation") != meta["generation"]:
                return {"state": "stale"}
            text, _ = snapshot(body["path"])
            if settings(Path.home() / CONFIG) != env:
                return {"state": "stale"}
            return {"state": "opened", "text": text}

        files, coverage = index._inventory(scoped, deadline)
        if files != expected:
            return {"state": "stale"}

        def describe(path):
            text, info = snapshot(path)
            words, links, tags = features(text)
            return {"path": path, "date": note_date(path, info, tz), "tags": tags}, words, links

        nodes, terms, targets = [], [], []
        for node, words, links in index._parallel(describe, sorted(files), deadline):
            nodes.append(node)
            terms.append(words)
            targets.append(links)
        data = graph(nodes, terms, targets, deadline)
        if index._inventory(scoped, deadline) != (files, coverage) or settings(Path.home() / CONFIG) != env:
            return {"state": "stale"}
        return {"state": "ready", "generation": meta["generation"], "indexedAt": meta["indexed_at"],
                "scope": sorted({p[0] for p in allowed}), "missing": bool(coverage["missing_roots"]), **data}
    except VaultAccessError as exc:
        if exc.code in {"index_stale", "source_changed", "not_found"}:
            return {"state": "stale"}
        if exc.code in {"deadline_exceeded", "inventory_limit_exceeded"}:
            return {"state": "limit"}
        return {"state": "unavailable"}
    except (KeyError, OSError, ValueError, TypeError, AttributeError, sqlite3.Error):
        return {"state": "unavailable"}
