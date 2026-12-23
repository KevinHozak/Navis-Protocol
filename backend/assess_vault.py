"""Aggregate-only, local knowledge benchmark. Synthetic by default."""
import argparse
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import json
import os
from pathlib import Path
import tempfile
from time import monotonic
from unittest.mock import patch

from services import area_tags, discovery, documents, knowledge_map, wikilinks
from services import vault_index as index
from services.vault_access import VaultAccessError, VaultPolicy
from services.vault_limits import scan_timeout_seconds
from services.vault_settings import settings

DAY = "Journal/2025/01/2025-01-02.md"
GUIDE = "Library/Guide #1.md"
TARGET = "Library/Advice.md"
QUERY = "Evening walk for better sleep"
SUCCESS = {"ready", "empty"}
STATES = SUCCESS | {"stale", "changed", "limit", "unavailable", "unconfigured"}


def fixture(home):
    root, state = home / "vault", home / "state"
    for path, text in {
        DAY: "Nightly stroll to improve sleep",
        GUIDE: "Walking in the evening for better rest. #area/self",
        TARGET: "Created: 2025-01-01\nSleep exercise meditation routine. [[Missing]] #wellness",
        "Library/Garden.md": "Garden plants and household chores. [[Library/Advice]]",
        "Library/Hidden/Private.md": QUERY,
        "Library/reference.txt": "Evening walk and sleep diary",
    }.items():
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(text.encode())
        os.utime(file, (1735776000, 1735776000))
    state.mkdir(mode=0o700)
    (state / "documents.json").write_text(json.dumps({"root": str(root), "documents": [
        {"file": "Library/reference.txt", "note": TARGET}]}), encoding="utf8")
    env = {"NAVIS_ROOT": str(root), "NAVIS_MCP_STATE_DIR": str(state), "NAVIS_MCP_TIMEZONE": "UTC",
           "NAVIS_MCP_ALLOWED_ROOTS": '["Journal","Library"]',
           "NAVIS_MCP_DENIED_PATHS": '["Library/Hidden"]'}
    config = home / wikilinks.CONFIG
    config.parent.mkdir()
    config.write_text('[mcp_servers.navis_vault_readonly]\nenabled_tools=["search_vault"]\nargs='
                      + json.dumps([str(Path(__file__).resolve().with_name("navis_vault_mcp.py"))])
                      + '\n[mcp_servers.navis_vault_readonly.env]\n'
                      + ''.join(f"{k}={json.dumps(v)}\n" for k, v in env.items()), encoding="utf8")


def snapshot(policy, state, budget):
    # Retain digests in memory only. Follow the document service's approval checks.
    captured = {}
    files, coverage = index._inventory(policy, monotonic() + budget, capture=captured)
    hashes = {p: digest for p, (_, digest) in captured.items()}
    attachments = {}
    for item in documents.approvals(policy, state):
        try:
            _, signature = documents.inspect_source(policy, item, files, hashes)
            digest = signature[0]
        except (OSError, VaultAccessError):
            digest = None
        attachments[item["file"], item["note"]] = digest
    return hashes, attachments, coverage


def measure(call, summarize):
    start = monotonic()
    try:
        data = call()
        elapsed = monotonic() - start
        state = data["state"]
        result = {"state": state if state in STATES else "error"}
        if state in SUCCESS:
            metrics = summarize(data)
            if any(type(v) not in (bool, int) for v in metrics.values()):
                raise ValueError
            result.update(metrics)
    except VaultAccessError as exc:
        elapsed = monotonic() - start
        result = {"state": {"index_stale": "stale", "deadline_exceeded": "limit",
                            "inventory_limit_exceeded": "limit"}.get(exc.code, "unavailable")}
    except Exception:
        # Never serialize exceptions, arbitrary service keys, labels or snippets.
        elapsed = monotonic() - start
        result = {"state": "error"}
    return dict(result, ms=round(1000 * elapsed, 3))


def quality(items, key, expected, live):
    result = {"suggestions": len(items), "with_evidence": sum(bool(i.get(key)) for i in items)}
    if key == "reason":
        result["with_evidence"] = sum(bool(i.get("reason")) or "similarity" in i for i in items)
        result["semantic"] = sum("similarity" in i for i in items)
    if not live:
        result["relevant"] = sum(expected(i) for i in items)
        result["top_hit"] = bool(items and expected(items[0]))
    return result


def trends(data):
    nodes = data["nodes"]
    return {"notes": len(nodes), "skipped": sum(data["skipped"].values()),
            "with_date_fields": sum(bool(n.get("dates")) for n in nodes),
            "with_recurring_topics": sum(bool(n["topics"]) for n in nodes)}


def document_counts(data):
    sources = data["sources"]
    return {"sources": len(sources), "hits": len(data["hits"]),
            "processed": sum(s["status"] == "processed" for s in sources),
            "failed": sum(s["status"] not in ("processed", "duplicate") for s in sources),
            "omitted_pages": sum(s.get("omitted", 0) for s in sources)}


def dashboard(data):
    """Count findings, never expose target identifiers or infer user decisions."""
    counts = {k: len(data[k]) for k in ("nodes", "links", "duplicates", "isolated", "untagged", "skipped")}
    causes = Counter(data["causes"])
    reasons = Counter(row.get("kind") or ("ambiguous" if row.get("ambiguous") else "unresolved")
                      for row in data["links"])
    eligible = set(data["repairable"])
    if (len(data["causes"]) != counts["links"] or len(eligible) != len(data["repairable"])
            or any(isinstance(i, bool) or not isinstance(i, int) for i in eligible)
            or not eligible.issubset(range(counts["links"]))):
        raise ValueError("Inconsistent maintenance evidence")
    return {**counts, "repair_candidates": len(eligible), "manual_links": counts["links"] - len(eligible),
            "attachments": reasons["attachment"], "unsupported": reasons["unsupported"],
            "ambiguous": reasons["ambiguous"], "unresolved": reasons["unresolved"],
            "recurring_causes": sum(n > 1 for n in causes.values()),
            "links_with_recurring_cause": sum(n for n in causes.values() if n > 1),
            "complete_scope": not data["missing"]}


def history(data):
    options = data["options"]
    return {"eligible": data["total"], "sampled": len(data["rows"]),
            "skipped": sum(r["skipped"] for r in data["rows"]),
            "suggestions": len(options), "with_evidence": sum(bool(o.get("topics")) for o in options)}


def classification(data):
    queue = data["queue"]
    return {**{k: data[k] for k in ("scanned", "skipped", "tagged", "covered")},
            "potential_gain": sum(row["gain"] for row in queue)}


def map_counts(data, sample=None):
    edges = data["edges"]
    inferred = {(e["a"], e["b"]) for e in edges if not e["linkedFrom"]}
    result = {"notes": len(data["nodes"]), "edges": len(edges), "clusters": len(data["clusters"]),
              "inferred": len(inferred), "saved": len(edges) - len(inferred)}
    if not sample or sample.get("generation") != data["generation"]:
        return result
    pairs = sample.get("pairs")
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= 512:
        return result
    seen = set()
    labels = ("useful", "series", "recurring", "uncertain")
    counts = {k: 0 for k in labels}
    kept = dict(counts)
    for row in pairs:
        if not isinstance(row, list) or len(row) != 3:
            return result
        a, b, label = row
        if (not all(isinstance(i, int) and not isinstance(i, bool) for i in (a, b))
                or not 0 <= a < b < result["notes"] or (a, b) in seen or label not in labels):
            return result
        seen.add((a, b))
        counts[label] += 1
        kept[label] += (a, b) in inferred
    return {**result, **{f"sample_{k}": v for k, v in counts.items()},
            **{f"retained_{k}": v for k, v in kept.items()}}


def services(policy, state, budget, hashes, live, *, sample=None):
    root = policy.root
    journal = sorted(p for p in hashes if wikilinks.kind(p) == "Journal")
    library = sorted(p for p in hashes if area_tags.eligible(p))
    source = journal[-1] if journal else next(iter(library), None)
    target = next(iter(library), None)

    def search():
        data = index.search_vault(policy, state, {"query": "sleep"}, deadline=monotonic() + budget)
        return {"state": "ready", "matches": data["data"]["matches"], "truncated": data["truncated"]}

    def mapped(action, **kwargs):
        return knowledge_map.knowledge_map(root, dict(action=action, **kwargs))

    def tag_preview():
        return area_tags.area_tags(root, {"action": "preview", "source": target})

    def link_preview():
        return wikilinks.wikilinks(root, {"action": "preview", "source": source})

    def related():
        return discovery.discover(root, {"source": source or "", "passage": QUERY})

    def explore():
        return wikilinks.wikilinks(root, {"action": "history-preview"})

    return {
        "search": measure(search, lambda d: {"hits": len(d["matches"]), "truncated": d["truncated"]}),
        "discovery": measure(related, lambda d: quality(d.get("matches", []), "reason",
                                                       lambda i: i["path"] == GUIDE, live)),
        "wikilinks": measure(link_preview, lambda d: quality(d.get("pairs", []), "topics",
                             lambda i: i["notes"][1]["path"] == GUIDE, live)) if source else {"state": "no_sample"},
        "tags": measure(tag_preview, lambda d: quality(d["suggestions"], "topics",
                        lambda i: i["tag"] == "#area/self", live)) if target else {"state": "no_sample"},
        "mappings": measure(lambda: area_tags.area_tags(root, {"action": "mapping-list"}),
                            classification),
        "map": measure(lambda: mapped("map"), lambda d: map_counts(d, sample)),
        "dashboard": measure(lambda: mapped("health"), dashboard),
        "history": measure(explore, history),
        "trends": measure(lambda: mapped("trends"), trends),
        "documents": measure(lambda: mapped("documents", query="sleep"), document_counts),
    }


def assess(synthetic_home=None, *, sample=None, audit=None):
    live = synthetic_home is None
    config = Path.home() / wikilinks.CONFIG
    env = settings(config)
    policy = VaultPolicy.from_env(env)
    state = env["NAVIS_MCP_STATE_DIR"]
    budget = scan_timeout_seconds(env)
    start = monotonic()
    before = snapshot(policy, state, budget)
    hashes, attachments, coverage = before
    diagnostics = {"inventory_ms": round(1000 * (monotonic() - start), 3),
                   "notes": len(hashes), "approved_documents": len(attachments),
                   "missing_roots": len(coverage["missing_roots"]),
                   "journal": sum(p.startswith("Journal/") for p in hashes),
                   "library": sum(p.startswith("Library/") for p in hashes),
                   "link_eligible": sum(bool(wikilinks.kind(p)) for p in hashes)}
    if not live:
        if policy.root != synthetic_home / "vault" or Path(state) != synthetic_home / "state":
            raise ValueError
        for phase in ("clean_build", "unchanged_rebuild"):
            with patch.object(index, "_extract_features", wraps=index._extract_features) as extract:
                start = monotonic()
                index.rebuild_index(policy, state, deadline=start + budget)
                diagnostics[phase + "_ms"] = round(1000 * (monotonic() - start), 3)
                diagnostics[phase + "_extractions"] = extract.call_count

    def generation():
        with index.open_generation(policy, state, monotonic() + budget) as (db, meta, _, digests):
            if "indexed" not in diagnostics:
                semantic = meta.get("semantic", {})
                diagnostics.update(indexed=len(digests),
                                   semantic_ready=isinstance(semantic, dict) and semantic.get("status") == "ready",
                                   cached_features=len(index.feature_rows(db, meta, digests, monotonic() + budget)))
            return meta["generation"]

    try:
        first = generation()
    except VaultAccessError:
        first = None
    if audit is not None:
        audit(first, hashes, env, coverage, attachments)
    options = {"sample": sample} if sample is not None else {}
    runs = {phase: services(policy, state, budget, hashes, live, **options) for phase in ("cold", "warm")}
    unchanged = None
    try:
        if settings(config) == env:
            after = snapshot(policy, state, budget)
            if None not in attachments.values() and None not in after[1].values():
                unchanged = before == after
    except (OSError, VaultAccessError, ValueError):
        pass
    try:
        stable = first is not None and generation() == first
    except VaultAccessError:
        stable = False
    failures = sum(r["state"] not in SUCCESS | {"unconfigured", "no_sample"} or bool(r.get("failed"))
                   for run in runs.values() for r in run.values())
    quality_pass = None if live else all(
        run[name].get("top_hit") and run[name]["relevant"] == run[name]["suggestions"] == 1
        for run in runs.values() for name in ("tags", "discovery", "wikilinks"))
    return {"schema": 1, "mode": "live" if live else "synthetic", "diagnostics": diagnostics,
            "services": runs, "failed_calls": failures, "sources_unchanged": unchanged,
            "stable_index": stable, "quality_pass": quality_pass,
            "ok": unchanged is True and stable and not failures and quality_pass is not False}


def run(live):
    if live:
        return assess()
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        fixture(home)
        with patch.object(Path, "home", return_value=home):
            return assess(home)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", help="Read configured sources and existing index only")
    args = parser.parse_args()
    try:
        with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
            report = run(args.live)
    except Exception:
        report = {"schema": 1, "ok": False, "state": "assessment_failed", "sources_unchanged": None}
    print(json.dumps(report, sort_keys=True, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
