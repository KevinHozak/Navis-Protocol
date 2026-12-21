"""Reproducible local pilot. Uses synthetic notes, never the configured Vault."""
import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from contextlib import closing

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import vault_index as index
from services.discovery import Discovery
from services.vault_access import VaultPolicy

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


def measure(policy, state, cases):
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
    timings = []
    for kind, query, wanted in cases:
        start = time.perf_counter()
        strategy = Discovery("Journal/current.md", query, None)
        strategy.semantic_query = query
        hits = index.search_vault(policy, str(state), {"limit": 20}, discovery=strategy)
        timings.append(1000 * (time.perf_counter() - start))
        if wanted:
            results[kind] += int(bool(hits) and hits[0]["path"] == wanted)
        else:
            results["unrelated_with_hits"] += bool(hits)
        results["wrong_hits"] += sum(h["path"] != wanted for h in hits)
    mem = process.memory_info()
    return dict(results, build_ms=round(1000 * elapsed, 2),
                median_ms=round(statistics.median(timings), 2), max_ms=round(max(timings), 2),
                database_bytes=database.stat().st_size, vectors=pilot["count"] if pilot else 0,
                rss_delta=mem.rss-before, process_peak=getattr(mem, "peak_wset", None))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("assets", type=Path)
    args = parser.parse_args()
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
