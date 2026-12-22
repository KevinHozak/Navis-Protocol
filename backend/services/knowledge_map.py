"""Read-only, request-scoped Journal and Library topic graph."""
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
import hashlib
import json
import re
import sqlite3
import time
from zoneinfo import ZoneInfo

from services import vault_index as index
from services.area_tags import analyze, eligible
from services.discovery import concepts
from services.trend_dates import library_dates
from services.vault_access import VaultAccessError, VaultPolicy, _path_input, _snapshot
from services.vault_limits import scan_timeout_seconds
from services.vault_settings import settings
from services.knowledge_text import LINK, matching_lines
from services.link_targets import Catalog, form
from services.wikilinks import CONFIG

ROOTS = ("journal", "library")
COMMON = set("note journal library daily entry section review reviewed findings practical application "
             "source selected references uncertainty disagreements".split())


def features(text, *, trends=False):
    # Avoid interpreting link destinations, front matter, or code as shared subjects.
    words, links = Counter(), {}
    try:
        tags = analyze(text)[0] if "area/" in text.lower() else set()
        for number, line, scoring in matching_lines(text, trends=trends):
            for match in LINK.finditer(line):
                name = match[1].strip().casefold() + ("|" if match[2] is not None else "")
                links.setdefault(name, number)
            words.update(concepts(scoring))
    except ValueError:
        # An unclosed fence must not make the note or its existence disappear.
        return [], {}, None
    if trends:
        for word in "notes tasks today yesterday tomorrow day week month year time like really just also still much one two now".split():
            words.pop(word, None)
    for word in COMMON:
        words.pop(word, None)
    return [word for word, _ in words.most_common(48)], dict(sorted(links.items())), sorted(tags)


def note_date(path, modified, tz):
    if path.casefold().startswith("journal/"):
        try:
            return date.fromisoformat(Path(path).stem).isoformat()
        except ValueError:
            pass
    return datetime.fromtimestamp(modified, tz).date().isoformat()


def trend_report(nodes, terms, tz):
    """Keep only recurring terms in each collection. Never mix date semantics."""
    counts = Counter()
    skipped = Counter()
    rows = []
    for node, words in zip(nodes, terms):
        folder = node["path"].split("/", 1)[0].casefold()
        if node["tags"] is None:
            skipped[folder] += 1
            continue
        if folder == "journal":
            # Maps can fall back to modification time. Timelines must not.
            if Path(node["path"]).stem != node["date"]:
                skipped[folder] += 1
                continue
        counts.update((folder, word) for word in words)
        rows.append({**node, "folder": folder, "topics": words})
    for row in rows:
        row["topics"] = [w for w in row["topics"] if counts[row["folder"], w] >= 2]
    return {"nodes": rows, "skipped": dict(skipped), "today": datetime.now(tz).date().isoformat(),
            "timezone": str(tz)}


def maintenance(report, names, policy, documents, catalog, deadline, missing):
    """Opaque assessment keys and candidate flags. Reuse already authorized snapshots."""
    from types import SimpleNamespace
    from services.wikilinks import assess_match, kind

    def token(*values):
        return hashlib.sha256(json.dumps(values).encode()).hexdigest()[:32]

    scope = token(str(policy.root), policy.allowed, policy.denied)
    paths = [node["path"] for node in report["nodes"]]
    keys = {category: [token(scope, category, paths[i]) for i in report[category]]
            for category in ("untagged", "isolated", "skipped")}
    keys["duplicates"] = [token(scope, "duplicates", sorted(paths[i] for i in group))
                          for group in report["duplicates"]]
    keys["links"] = []
    causes = []
    pending = defaultdict(dict)
    for i, (entry, name) in enumerate(zip(report["links"], names)):
        path = paths[entry["source"]]
        reason = entry.get("kind", "ambiguous" if entry["ambiguous"] else "unresolved")
        causes.append(token(scope, reason, name.partition("|")[0]))
        keys["links"].append(token(scope, "links", path, name, reason))
        if not missing and reason == "unresolved" and kind(path) and catalog.unique(path):
            pending[path][entry["line"], name] = i

    def lookup(_, path):
        text, digest = documents[path][:2]
        return SimpleNamespace(path=path, text=text, digest=digest)

    eligible = []
    for path, findings in pending.items():
        index._check(deadline)
        source = lookup(policy, path)
        lines = source.text.splitlines()
        wanted = {line for line, _ in findings}
        try:
            for number, prose, _ in matching_lines(source.text):
                if number not in wanted:
                    continue
                line = lines[number - 1]
                candidates = set()
                for count, match in enumerate(LINK.finditer(prose), 1):
                    index._check(deadline)
                    if count > 32 or len(match[0]) > 4096:
                        candidates.clear()
                        break
                    name = match[1].strip().casefold() + ("|" if match[2] is not None else "")
                    key = (number, name)
                    if key not in findings or line[match.start():match.end()] != match[0]:
                        continue
                    row = {"kind": "unresolved"}
                    assess_match(policy, source, catalog, line, match, row, lookup)
                    if "after" in row:
                        candidates.add(findings[key])
                eligible.extend(sorted(candidates))
        except (ValueError, VaultAccessError) as exc:
            if isinstance(exc, VaultAccessError) and exc.code == "deadline_exceeded":
                raise
            # Malformed or inaccessible candidates never enable a write.
            continue
    return {"scopeId": scope, "findingIds": keys, "repairable": eligible, "causes": causes}


def health_report(nodes, edges, digests, problems):
    """Send only eligible source paths and line numbers, never target names or hashes."""
    connected = {edge[key] for edge in edges for key in ("a", "b")}
    groups = defaultdict(list)
    isolated, untagged, skipped = [], [], []
    for i, node in enumerate(nodes):
        groups[digests[node["path"]]].append(i)
        if node["tags"] is None:
            skipped.append(i)
            continue
        if not node["tags"]:
            untagged.append(i)
        if i not in connected:
            isolated.append(i)
    problems.sort(key=lambda item: (item["source"], item["line"]))
    return {"nodes": [{"path": n["path"]} for n in nodes],
            "links": problems, "duplicates": [ids for ids in groups.values() if len(ids) > 1],
            "untagged": untagged, "isolated": isolated, "skipped": skipped}


# Generic import labels are not good evidence, even when rare in a small Vault.
GENERIC = COMMON | set("pdf doc docx epub html txt file files document download imported export copy "
                       "version edition revised final draft part volume chapter pages untitled unknown "
                       "author title summary notes tasks day week month year time".split())


# These words can support a topic but are weak evidence on their own.
ROUTINE = GENERIC | set("""
morning afternoon checklist agenda schedule regular weekly monthly yearly weekday weekend
monday tuesday wednesday thursday friday saturday sunday january february march april may june
july august september october november december earlier later woke name idea much most
something anything nothing any few another else still quite mainly instead lot bad good cool
doesn didn true false pretty small busy looks saying questions ask words things
publisher published archived clipping copyright newsletter subscribe subscribers podcast episode
series bulletin dispatch issue updates bestseller yyyy
""".split())


def repeated_phrases(nodes, terms):
    """Collect recurring three-term runs in bounded Library feature rows."""
    counts = Counter()
    for node, row in zip(nodes, terms):
        if node["path"].casefold().startswith("library/"):
            counts.update(set(zip(row, row[1:], row[2:])))
    return {phrase for phrase, count in counts.items() if count >= 3}


def relevant(edge, nodes, terms, repeated):
    if edge["linkedFrom"]:
        return True
    topics = set(edge["topics"])
    if len(topics - ROUTINE) < 2:
        return False
    a, b = edge["a"], edge["b"]
    if all(nodes[i]["path"].casefold().startswith("library/") for i in (a, b)):
        names = [Path(nodes[i]["path"]).stem.casefold() for i in (a, b)]
        serials = [re.fullmatch(r"(.+?)\s+(?:#|issue\s+|episode\s+|part\s+)(\d+)", n) for n in names]
        if all(serials) and serials[0][1] == serials[1][1] and serials[0][2] != serials[1][2]:
            return False
    if edge.get("basis") != "title":
        if all(nodes[i]["path"].casefold().startswith("journal/") for i in (a, b)):
            # Identical opening checklists can dominate otherwise unrelated days.
            if len(terms[a]) >= 12 and terms[a][:12] == terms[b][:12] and terms[a] != terms[b]:
                return False
        elif all(nodes[i]["path"].casefold().startswith("library/") for i in (a, b)):
            def boilerplate(row):
                return {p for p in zip(row, row[1:], row[2:]) if p in repeated}
            common = boilerplate(terms[a]) & boilerplate(terms[b])
            if common:
                words = {word for phrase in common for word in phrase}
                if len(topics & words) >= 2 and len(topics - words - ROUTINE) < 2:
                    return False
    if edge.get("basis") == "title":
        # A repeated series prefix with different subtitles is weak evidence.
        parts = [re.split(r"\s+[-:|]\s+|:\s+", Path(nodes[edge[k]]["path"]).stem.casefold(), maxsplit=1)
                 for k in ("a", "b")]
        if all(len(p) == 2 for p in parts) and parts[0][0] == parts[1][0]:
            return bool((set(concepts(parts[0][1])) & set(concepts(parts[1][1]))) - ROUTINE)
    return True


def additional_edges(nodes, terms, postings, pairs, deadline):
    """Give isolated notes up to two neighbors without changing saved links."""
    connected = {i for pair in pairs for i in pair}
    isolated = set(range(len(nodes))) - connected
    if not isolated:
        return []
    # Only visible filenames contribute title evidence. Never infer from a folder.
    titles = []
    names = defaultdict(list)
    for i, node in enumerate(nodes):
        index._check(deadline)
        words = set()
        if terms[i] and node["path"].casefold().startswith("library/"):
            words = set(concepts(Path(node["path"]).stem)) - GENERIC
            for word in words:
                names[word].append(i)
        titles.append(words)

    rare = min(64, max(4, len(nodes) // 5))
    ceiling = min(256, max(4, len(nodes) // 5))
    candidates = {}
    for basis, rows, lookup in (("body", terms, postings), ("title", titles, names)):
        usable = [{w for w in row if w not in GENERIC and 1 < len(lookup[w]) <= ceiling}
                  for row in rows]
        for i in sorted(isolated):
            index._check(deadline)
            if basis == "title" and len(terms[i]) >= 10:
                continue
            # Only uncommon words generate candidates. Mid-frequency words can
            # corroborate a pair, but cannot cause a quadratic all-pairs scan.
            votes = Counter(j for w in usable[i] if len(lookup[w]) <= rare for j in lookup[w] if j != i)
            best = []
            for j, count in votes.items():
                if count < 2:
                    continue
                common = usable[i] & usable[j]
                overlap = len(common)
                if basis == "title":
                    score = 2 * overlap / (len(rows[i]) + len(rows[j]))
                    if overlap < 3 or score < 0.4:
                        continue
                else:
                    score = 2 * overlap / (len(usable[i]) + len(usable[j]))
                    if overlap < 4 or score < 0.13:
                        continue
                best.append((-score, -overlap, -count, j))
            for score, strength, _, j in sorted(best)[:2]:
                a, b = sorted((i, j))
                if (a, b) in candidates:
                    continue
                topics = sorted(usable[i] & usable[j], key=lambda w: (len(lookup[w]), w))
                candidates[a, b] = (basis, score, strength, a, b, topics[:5])

    # Cap both ends, including popular destinations. Prefer body evidence.
    degree = Counter()
    extra = []
    for basis, _, _, a, b, topics in sorted(candidates.values()):
        index._check(deadline)
        if degree[a] < 2 and degree[b] < 2:
            extra.append({"a": a, "b": b, "topics": topics, "linkedFrom": [], "basis": basis})
            degree[a] += 1
            degree[b] += 1
    return extra


def graph(nodes, terms, targets, deadline, *, health_digests=None, assessment=None):
    """Sparse overlap scoring. Bound postings instead of comparing every note pair."""
    indices = {node["path"]: i for i, node in enumerate(nodes)}
    catalog = Catalog(indices)
    classification = Counter()
    postings = defaultdict(list)
    for i, node in enumerate(nodes):
        for word in terms[i]:
            postings[word].append(i)

    pairs, problems = {}, []
    for i, links in enumerate(targets):
        index._check(deadline)
        for name in links:
            raw, alias, _ = name.partition("|")
            status, path = catalog.resolve(nodes[i]["path"], raw)
            classification.update(form(raw))
            if alias:
                classification["alias"] += 1
            classification[status] += 1
            if status != "resolved":
                if health_digests is not None:
                    issue = {"source": i, "line": links[name], "ambiguous": status == "ambiguous"}
                    if status in ("attachment", "unsupported"):
                        issue["kind"] = status
                    issue["_name"] = name
                    problems.append(issue)
                    if len(problems) > 100000:
                        raise VaultAccessError("inventory_limit_exceeded")
                continue
            j = indices[path]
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
    extra = additional_edges(nodes, terms, postings, pairs, deadline)
    # Filter after nomination so removing weak matches never promotes new ones.
    repeated = repeated_phrases(nodes, terms)
    edges = [e for e in edges if relevant(e, nodes, terms, repeated)]
    extra = [e for e in extra if relevant(e, nodes, terms, repeated)]
    if health_digests is not None:
        report = health_report(nodes, edges + extra, health_digests, problems)
        names = [problem.pop("_name") for problem in problems]
        if assessment:
            report.update(assessment(report, names, catalog))
        return {**report, "linkKinds": dict(classification)}
    edges.sort(key=lambda e: (-len(e["topics"]), e["a"], e["b"]))
    edges.extend(extra)
    for edge in extra:
        for i in (edge["a"], edge["b"]):
            salient[i].update(edge["topics"])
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
        if action == "documents":
            from services.documents import documents
            result = documents(policy, env["NAVIS_MCP_STATE_DIR"], body, deadline)
            if settings(Path.home() / CONFIG) != env:
                return {"state": "stale"}
            return result
        if action not in ("map", "read", "health", "trends"):
            return {"state": "unavailable"}
        with index.open_generation(policy, env["NAVIS_MCP_STATE_DIR"], deadline) as (db, meta, recorded, digests):
            expected = {p: data for p, data in recorded.items() if p.split("/", 1)[0].casefold() in ROOTS}
            cached = {} if action == "read" else index.feature_rows(db, meta, digests, deadline)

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

        documents = {}
        files, coverage = index._inventory(scoped, deadline, capture=documents)
        if files != expected or any(documents[path][1] != digests[path] for path in files):
            return {"state": "stale"}

        from services import area_mappings as mappings
        from services.tag_metadata import vocabulary
        rules = mappings.load(policy, env)
        nodes, terms, targets = [], [], []
        for path in sorted(files):
            index._check(deadline)
            if path in cached:
                words, links, tags = json.loads(cached[path])[int(action == "trends")]
            else:
                # Legacy generations stay usable until the next local refresh.
                words, links, tags = features(documents[path][0], trends=action == "trends")
            day = note_date(path, files[path][1] / 1e9, tz)
            node = {"path": path, "date": day, "tags": (tags or []) if action == "map" else tags}
            if action == "trends" and tags is not None and path.casefold().startswith("library/"):
                node["dates"] = library_dates(documents[path][0], tz)
            if rules and tags is not None and eligible(path):
                try:
                    mapped = mappings.mapped(vocabulary(documents[path][0]), rules)
                except ValueError:
                    mapped = set()
                if mapped:
                    node.update(native=tags, mapped=sorted(mapped), tags=sorted(mapped.union(tags)))
            nodes.append(node)
            terms.append(words)
            targets.append(links)
        if action == "trends":
            data = trend_report(nodes, terms, tz)
        else:
            def assessment(report, names, catalog):
                return maintenance(report, names, scoped, documents, catalog, deadline, coverage["missing_roots"])

            data = graph(nodes, terms, targets, deadline, health_digests=digests if action == "health" else None,
                         assessment=assessment)
        if action == "map":
            for edge in data["edges"]:
                if not edge["linkedFrom"]:
                    pair = sorted(nodes[edge[k]]["path"] for k in ("a", "b"))
                    key = json.dumps([str(policy.root), *pair])
                    edge["dismissalId"] = hashlib.sha256(key.encode()).hexdigest()
        if index._inventory(scoped, deadline) != (files, coverage) or settings(Path.home() / CONFIG) != env:
            return {"state": "stale"}
        mappings.check(policy, env, rules)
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
