"""Local, read-only top-five benchmark. Keep plans and reports outside the repo."""
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
from statistics import median
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import vault_index as index
from services.vault_access import VaultPolicy, _note_lines, _path_input, _snapshot
from services.vault_limits import scan_timeout_seconds
from services.vault_settings import settings

KINDS = ("exact", "paraphrase", "historical", "negative")
MAX_INPUT = 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError("Invalid or incomplete benchmark")


def validate(cases):
    require(isinstance(cases, list) and 1 <= len(cases) <= 128)
    seen = set()
    questions = {}
    sources = {}
    for case in cases:
        require(set(case) == {"id", "kind", "judge", "question", "query", "evidence"})
        require(case["kind"] in KINDS and case["judge"] in ("agent", "human"))
        for key in ("id", "question", "query"):
            require(isinstance(case[key], str) and case[key].strip())
        index._query(case["query"])
        identity = case["judge"], case["id"]
        require(identity not in seen)
        seen.add(identity)
        question = case["question"], case["query"], case["kind"]
        require(questions.setdefault(case["id"], question) == question)
        evidence = case["evidence"]
        require(isinstance(evidence, list) and len(evidence) <= 8)
        require((not evidence) == (case["kind"] == "negative"))
        for item in evidence:
            require(set(item) == {"path", "line", "sha256"})
            require(isinstance(item["path"], str) and item["path"].casefold().endswith(".md"))
            require(isinstance(item["line"], int) and not isinstance(item["line"], bool) and item["line"] > 0)
            digest = item["sha256"]
            require(sources.setdefault(item["path"], digest) == digest)
            require(isinstance(digest, str) and len(digest) == 64 and
                    all(c in "0123456789abcdef" for c in digest))


def score(cases, rows):
    """Consume (response, milliseconds) pairs in frozen case order."""
    validate(cases)
    groups = defaultdict(list)
    generation = None
    for case, (response, ms) in zip(cases, rows, strict=True):
        require(isinstance(ms, (int, float)) and not isinstance(ms, bool) and math.isfinite(ms) and ms >= 0)
        require(response["status"] == "ok")
        coverage = response["coverage"]
        require(coverage["index_state"] == "current" and not coverage["unvalidated_roots"])
        require(isinstance(coverage["generation"], str) and coverage["generation"])
        require(generation in (None, coverage["generation"]))
        generation = coverage["generation"]
        hits = response["data"]["matches"]
        require(isinstance(hits, list) and len(hits) <= 5)
        require(isinstance(response["truncated"], bool) and (hits or not response["truncated"]))
        expected = {e["path"]: e["sha256"] for e in case["evidence"]}
        ranks = []
        cited = False
        for rank, hit in enumerate(hits, 1):
            require(isinstance(hit["path"], str) and hit["path"])
            if hit["path"] in expected:
                require(1 <= hit["start_line"] <= hit["end_line"])
                require(hit["sha256"] == expected[hit["path"]])
                ranks.append(rank)
                cited |= any(e["path"] == hit["path"] and
                             hit["start_line"] <= e["line"] <= hit["end_line"]
                             for e in case["evidence"])
        kind = case["kind"]
        result = (1 in ranks, bool(ranks), cited, not hits, ms)
        groups[case["judge"], kind].append(result)
        if kind != "negative":
            groups[case["judge"], "positive"].append(result)

    report = {}
    for (judge, kind), batch in groups.items():
        first, five, cited, empty, times = zip(*batch)
        row = {"n": len(batch), "median_ms": round(median(times), 2)}
        if kind == "negative":
            row.update(correct_empty=sum(empty))
        else:
            row.update(top1=sum(first), top5=sum(five), evidence_line_hit5=sum(cited),
                       empty=sum(empty))
        report.setdefault(judge, {})[kind] = row
    return report


def run(cases, config, *, context=False):
    validate(cases)
    if context:
        from services.vault_context import get_vault_context
        search = get_vault_context
    else:
        search = index.search_vault
    env = settings(config)
    policy = VaultPolicy.from_env(env)
    state = env["NAVIS_MCP_STATE_DIR"]
    budget = scan_timeout_seconds(env)

    def check():
        require(settings(config) == env)
        with index.open_generation(policy, state, time.monotonic() + budget) as (_, meta, _, digests):
            for case in cases:
                for item in case["evidence"]:
                    path = item["path"]
                    require(digests.get(path) == item["sha256"])
                    _, text, digest, _ = _snapshot(policy, _path_input(path))
                    require(digest == item["sha256"])
                    require(_note_lines(text)[item["line"] - 1].strip())
            require(settings(config) == env)
            return meta["generation"], hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()

    generation, inventory = check()

    def measure():
        for case in cases:
            require(settings(config) == env)
            start = time.monotonic()
            response = search(policy, state, {"query": case["query"], "limit": 5}, deadline=start + budget)
            elapsed = (time.monotonic() - start) * 1000
            require(settings(config) == env and response["coverage"]["generation"] == generation)
            yield response, elapsed

    report = score(cases, measure())
    require(check() == (generation, inventory))
    # Private comparison identifiers. Never output queries, paths or snippets.
    key = json.dumps([cases, generation, inventory], ensure_ascii=False, sort_keys=True).encode()
    return {"comparison_key": hashlib.sha256(key).hexdigest(), "results": report,
            "method": "context" if context else "keyword"}


def main():
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        require(len(raw) <= MAX_INPUT)
        require(sys.argv[1:] in ([], ["--context"]))
        result = run(json.loads(raw.decode("utf-8-sig")), Path.home() / ".codex/config.toml",
                     context=bool(sys.argv[1:]))
        print(json.dumps(result, sort_keys=True))
    except Exception:
        sys.exit("No report. Check private plan, access, source evidence and index freshness.")


if __name__ == "__main__":
    main()
