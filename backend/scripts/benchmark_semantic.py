"""Reproducible local pilot. Synthetic by default. Private evaluation requires an explicit plan."""
import argparse
import json
import re
from pathlib import Path
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from collections import Counter
from contextlib import closing
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import vault_index as index
from services.discovery import Discovery
from services.vault_access import VaultPolicy, _path_input, _snapshot

PAIRS = [
    ("My car will not start", "I cannot get the automobile to run"),
    ("A physician examined the child", "The doctor checked the young patient"),
    ("The flight was called off", "The airline canceled my plane trip"),
    ("Fix the broken water pipe", "Repair a leaking plumbing line"),
    ("The puppy needs to eat", "Feed the hungry little dog"),
    ("She purchased a new home", "She bought a house"),
    ("The concert tickets cost too much", "Admission to the music show was expensive"),
    ("A nightly stroll to improve sleep", "Evening walking for better rest"),
]
NAMES = ["Cobalt Finch", "Atlas Grove", "Orchid Harbor", "Juniper Ridge"]
UNRELATED = ["Volcanic ash deposits", "A beetle crawls across green moss",
             "Quantum mechanics lecture", "Baking sourdough bread"]


def populate(root):
    (root / "Journal").mkdir(parents=True)
    (root / "Library").mkdir()
    (root / "Journal/current.md").write_text("Current entry", encoding="utf8")
    cases = []
    for i, (query, target) in enumerate(PAIRS):
        path = f"Library/pair-{i}.md"
        (root / path).write_text(target, encoding="utf8")
        cases.append(("paraphrase", query, path))
    for i, name in enumerate(NAMES):
        path = f"Library/name-{i}.md"
        (root / path).write_text(name + " project update", encoding="utf8")
        cases.append(("name", name, path))
    for i, text in enumerate(("New ceramic glaze samples", "A scheduled database migration",
                              "Blue paint and wood trim", "Swimming in cold water")):
        (root / f"Library/other-{i}.md").write_text(text, encoding="utf8")
    return cases + [("unrelated", query, None) for query in UNRELATED]


def validate_selection(policy, plan):
    """Validate a private evaluation plan without reading note contents or enabling indexing."""
    from services.vault_access import _parts

    if not isinstance(plan, dict) or plan.get("enabled") is not True:
        raise ValueError("Explicit evaluation opt-in required")
    notes, cases = plan.get("notes"), plan.get("cases")
    if not isinstance(notes, list) or not 1 <= len(notes) <= 16:
        raise ValueError("Select 1 to 16 individual notes")
    if not isinstance(cases, list) or not 3 <= len(cases) <= 32:
        raise ValueError("Supply 3 to 32 judged queries")
    seen = set()
    for note in notes:
        if not isinstance(note, str):
            raise ValueError("Invalid note")
        raw = _path_input(note)
        parts = _parts(raw)
        if (len(parts) < 2 or "/".join(parts) != note or parts[0] not in ("Library", "Journal")
                or note.casefold() in seen):
            raise ValueError("Invalid or duplicate note")
        policy.resolve(raw)
        seen.add(note.casefold())
    queries, kinds, judged = set(), set(), []
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"kind", "query", "expected"}:
            raise ValueError("Each query needs a relevance judgment")
        kind, query, expected = case["kind"], case["query"], case["expected"]
        if not isinstance(query, str) or not 1 <= len(query) <= 512:
            raise ValueError("Invalid query")
        key = " ".join(query.casefold().split())
        if key in queries or len(Discovery("", query, None).keys) < 2:
            raise ValueError("Duplicate or ineligible query")
        if kind not in ("paraphrase", "name", "exact", "historical", "unrelated") or (
                expected is not None if kind == "unrelated" else expected not in notes):
            raise ValueError("Invalid relevance judgment")
        queries.add(key)
        kinds.add(kind)
        judged.append((kind, query, expected))
    if kinds not in ({"paraphrase", "name", "unrelated"}, {"exact", "paraphrase", "historical", "unrelated"}):
        raise ValueError("Include a complete pilot or retrieval case set")
    return judged


def measure(policy, state, cases, *, rankings=None):
    import psutil
    process = psutil.Process()
    before = process.memory_info().rss
    start = time.perf_counter()
    index.rebuild_index(policy, str(state), deadline=time.monotonic() + 60)
    elapsed = time.perf_counter() - start
    database = state / "vault-index.db"
    with closing(sqlite3.connect(database)) as db:
        pilot = json.loads(db.execute("SELECT value FROM metadata").fetchone()[0]).get("semantic")
        if pilot and pilot["status"] != "ready":
            raise RuntimeError("Pilot unavailable. Check pinned assets and dependencies.")
    results = {"name": 0, "paraphrase": 0, "unrelated_with_hits": 0, "wrong_hits": 0}
    top_three = Counter()
    timings = []
    returned = semantic_hits = 0
    for kind, query, wanted in cases:
        start = time.perf_counter()
        strategy = Discovery("", query, None)
        strategy.semantic_query = query
        hits = index.search_vault(policy, str(state), {"limit": 20}, discovery=strategy)
        timings.append(1000 * (time.perf_counter() - start))
        returned += len(hits)
        semantic_hits += sum("similarity" in h for h in hits)
        if rankings is not None:
            rankings.append([h["path"] for h in hits])
        if wanted:
            results[kind] = results.get(kind, 0) + int(bool(hits) and hits[0]["path"] == wanted)
            top_three[kind] += int(any(h["path"] == wanted for h in hits[:3]))
        else:
            results["unrelated_with_hits"] += bool(hits)
        results["wrong_hits"] += sum(h["path"] != wanted for h in hits)
    mem = process.memory_info()
    return dict(results, top_three=dict(top_three), returned=returned, semantic_hits=semantic_hits, build_ms=round(1000 * elapsed, 2),
                median_ms=round(statistics.median(timings), 2), max_ms=round(max(timings), 2),
                database_bytes=database.stat().st_size, vectors=pilot["count"] if pilot else 0,
                rss_delta=mem.rss-before, process_peak=getattr(mem, "peak_wset", None))


def article_lines(text):
    """Recognize a divider-wrapped export, never a generic YAML header."""
    lines = text.splitlines()
    if (len(lines) < 7 or lines[0] != "---" or not lines[1].startswith("# ")
            or not re.fullmatch(r"\*Source: [^*\r\n]+\.pdf\*", lines[2], re.I)
            or lines[3].strip() or not lines[4].startswith("### ")):
        return None
    # Keep line offsets, drop the source and everything after the article.
    for end in range(6, len(lines)):
        if lines[end].strip() in ("---", "..."):
            if lines[end] != "---":
                return None
            lines[0] = lines[2] = ""
            return "\n".join(lines[:end])
    return None


def exclusion_reasons(text):
    """For a zero-passage note, count each observed reason once, without source data."""
    from services.knowledge_text import FIELD, HEADING, matching_lines

    reasons = set()
    if article_lines(text) is not None:
        reasons.add("article_divider")
    try:
        for _, line, scoring in matching_lines(text, trends=True):
            sample = " ".join(scoring[:220].split())
            if not sample:
                stripped = line.strip()
                if HEADING.match(stripped):
                    reasons.add("heading")
                elif FIELD.match(stripped):
                    reasons.add("metadata")
                else:
                    reasons.add("masked")
            elif len(sample) < 8:
                reasons.add("short")
            elif len(sample.split()) < 2:
                reasons.add("single_word")
    except ValueError:
        return {"invalid_structure"}
    return reasons or {"no_visible_prose"}


STRATEGIES = ("current", "headings", "compact", "article")


def fallback_passages(text, strategy, original):
    """Use only masked, line-addressable text when production returns nothing."""
    from services.knowledge_text import HEADING, matching_lines
    from services.semantic import LINES

    baseline = original(text)
    if baseline or strategy == "current":
        return baseline
    if strategy == "article":
        text = article_lines(text)
        if text is None:
            return {}
    result, seen = {}, set()
    try:
        for number, line, scoring in matching_lines(text):
            heading = HEADING.match(line.strip())
            if strategy == "article" and heading and number != 2:
                continue
            if not heading and (strategy == "headings" or scoring.lstrip().startswith("#")):
                continue
            # Strip structure only after masking. Never feed raw fields to the encoder.
            sample = re.sub(r"^\s*(?:#{1,6}\s+|(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?)",
                            "", scoring[:220])
            sample = " ".join(sample.split())
            minimum = 5 if strategy == "compact" else 8
            if (len(result) < LINES and len(sample) >= minimum and sample.casefold() not in seen
                    and len(re.findall(r"[^\W\d_]+", sample)) >= 2):
                result[number] = sample
                seen.add(sample.casefold())
        # Exhaust the generator to catch malformed endings even at the line cap.
    except ValueError:
        return {}
    return result


def evaluate(plan, assets, config, *, strategy="current"):
    """Run in a dedicated benchmark process. Restore the extractor on every exit."""
    from services import semantic

    if strategy not in STRATEGIES:
        raise ValueError("Unknown extraction strategy")
    original = semantic.passages

    def extract(text):
        return fallback_passages(text, strategy, original)

    if strategy == "current":
        report = _evaluate(plan, assets, config)
    else:
        with patch.object(semantic, "passages", extract):
            report = _evaluate(plan, assets, config)
    return {"strategy": strategy, **report}


def _evaluate(plan, assets, config):
    """Measure isolated snapshots. Never refresh or configure the production index."""
    from services import semantic
    from services.vault_settings import settings

    env = settings(config)
    live = VaultPolicy.from_env(env)
    cases = validate_selection(live, plan)
    aliases = {name: f"{name.split('/')[0]}/{i:02}.md"
               for i, name in enumerate(sorted(plan["notes"]))}
    cases = [(kind, query, aliases.get(target)) for kind, query, target in cases]
    signatures = {}

    def check():
        if settings(config) != env:
            raise ValueError("Scope changed")
        live.require_root()
        for name, digest in signatures.items():
            if _snapshot(live, _path_input(name))[2] != digest:
                raise ValueError("Selection changed")

    # Validate the temporary parent before creating any private copies.
    parent = Path(tempfile.gettempdir()).resolve()
    if parent == live.root or live.root in parent.parents:
        raise ValueError("Unsafe temporary directory")
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        base = Path(tmp)
        root, state = base / "notes", base / "state"
        roots = sorted({name.split("/")[0] for name in aliases})
        for folder in roots:
            (root / folder).mkdir(parents=True)
        eligible = 0
        exclusions = Counter()
        check()
        for name, alias in aliases.items():
            _, text, digest, _ = _snapshot(live, _path_input(name))
            signatures[name] = digest
            samples = semantic.passages(text)
            if samples:
                eligible += 1
                control = alias, next(iter(samples.values()))
            else:
                exclusions.update(exclusion_reasons(text))
            (root / alias).write_bytes(text.encode("utf8"))
        check()
        policy = VaultPolicy.from_env({"NAVIS_ROOT": str(root), "NAVIS_MCP_TIMEZONE": live.timezone,
                                       "NAVIS_MCP_ALLOWED_ROOTS": json.dumps(roots)})
        baseline, revoked = [], []
        lexical = measure(policy, state, cases, rankings=baseline)
        directory = state / "semantic-model"
        directory.mkdir()
        for name, (size, _) in semantic.ASSETS.items():
            (directory / name).write_bytes(semantic.local_bytes(assets / name, size))
        switch = state / "semantic.json"
        check()
        switch.write_text(json.dumps({"enabled": True, "root": str(root), "prefixes": list(aliases.values())}),
                          encoding="utf8")
        hybrid = measure(policy, state, cases)
        if not eligible or not hybrid["vectors"]:
            raise ValueError("No usable vectors")
        # The production strategy silently falls back on inference errors.
        # Verify a real stored passage can be retrieved before accepting a zero gain.
        with index.open_generation(policy, str(state), time.monotonic() + 10) as (db, meta, _, digests):
            _, prefixes = semantic.configuration(policy, state, index.FEATURE_VERSION)
            ranked = semantic.rank(db, state, meta["semantic"], control[1], digests, prefixes)
            if not any(path == control[0] for _, path, _ in ranked):
                raise ValueError("Positive control failed")
        switch.unlink()
        for _, query, _ in cases:
            strategy = Discovery("", query, None)
            strategy.semantic_query = query
            hits = index.search_vault(policy, str(state), {"limit": 20}, discovery=strategy)
            if any("similarity" in h for h in hits):
                raise ValueError("Revocation failed")
            revoked.append([h["path"] for h in hits])
        if revoked != baseline:
            raise ValueError("Lexical results changed")
        index.rebuild_index(policy, str(state), deadline=time.monotonic() + 60)
        with index.open_generation(policy, str(state), time.monotonic() + 10) as (db, meta, _, _):
            if "semantic" in meta or db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic'").fetchone():
                raise ValueError("Vectors retained")
        check()
    return {"notes": len(aliases), "eligible": eligible, "revoked": True,
            "excluded_notes_by_reason": dict(sorted(exclusions.items())),
            "queries": {k: sum(kind == k for kind, _, _ in cases) for k in ("paraphrase", "name", "exact", "historical", "unrelated")},
            "lexical": lexical, "hybrid": hybrid}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("assets", type=Path)
    parser.add_argument("--strategy", choices=STRATEGIES, default="current")
    parser.add_argument("--private-stdin", action="store_true", help="Read an opt-in evaluation plan from stdin")
    args = parser.parse_args()
    if not args.private_stdin and args.strategy != "current":
        parser.error("Alternative strategies require a private evaluation plan")
    if args.private_stdin:
        from services.wikilinks import CONFIG
        try:
            raw = sys.stdin.buffer.read(65537)
            if len(raw) > 65536:
                raise ValueError
            report = evaluate(json.loads(raw), args.assets, Path.home() / CONFIG, strategy=args.strategy)
        except Exception:
            sys.exit("Private evaluation failed. Check plan, access, assets and runtime.")
        print(json.dumps(report))
        return
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "vault"
        state = Path(tmp) / "state"
        cases = populate(root)
        policy = VaultPolicy.from_env({"NAVIS_ROOT": str(root), "NAVIS_MCP_TIMEZONE": "UTC",
                                       "NAVIS_MCP_ALLOWED_ROOTS": '["Journal","Library"]'})
        print("lexical", measure(policy, state, cases))
        directory = state / "semantic-model"
        directory.mkdir()
        for name in ("tokenizer.json", "model.onnx"):
            shutil.copyfile(args.assets / name, directory / name)
        (state / "semantic.json").write_text(json.dumps(
            {"enabled": True, "root": str(root), "prefixes": ["Library"]}), encoding="utf8")
        print("hybrid", measure(policy, state, cases))


if __name__ == "__main__":
    main()
