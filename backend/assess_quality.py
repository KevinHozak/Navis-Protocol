"""Private, aggregate-only quality assessment. No live access without --live."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import assess_vault as base
from scripts import benchmark_retrieval as benchmark


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def collect(home, inputs):
    """Bind external evidence to the measured inventory without exporting it."""
    sample = inputs.get("connections")
    if not isinstance(sample, dict):
        sample = None
    binding = {}

    def bind(generation, hashes, env, coverage, attachments):
        inventory = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
        scope = env if home is None else "fixture-v1"
        binding["workload"] = fingerprint([scope, inventory, sorted(attachments.items()), coverage])
        if sample and generation and sample.get("generation") == generation:
            binding["sample"] = fingerprint(sample)
        plan = inputs.get("plan")
        if plan and generation:
            try:
                benchmark.validate(plan)
                if all(hashes.get(e["path"]) == e["sha256"] for case in plan for e in case["evidence"]):
                    binding["retrieval"] = fingerprint([plan, generation, inventory])
            except (KeyError, ValueError, TypeError):
                pass

    report = base.assess(home, sample=sample, audit=bind)
    return report, binding


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def retrieval(evidence, key, plan):
    """Only use known counters from a matching context benchmark."""
    if (not key or not isinstance(evidence, dict) or evidence.get("method") != "context"
            or evidence.get("comparison_key") != key):
        return None
    try:
        groups = evidence["results"]["agent"]
        result = {}
        for group in ("positive", "negative", "exact", "historical", "paraphrase"):
            expected = sum(c["judge"] == "agent" and (c["kind"] != "negative" if group == "positive"
                           else c["kind"] == group) for c in plan)
            if not expected:
                continue
            row = groups[group]
            keys = ("correct_empty",) if group == "negative" else ("top1", "top5", "evidence_line_hit5", "empty")
            if (not number(row["n"]) or row["n"] != expected or not number(row["median_ms"])
                    or not all(number(row[k]) and isinstance(row[k], int) and row[k] <= expected for k in keys)):
                return None
            if group != "negative" and (max(row["top1"], row["evidence_line_hit5"]) > row["top5"]
                                        or row["top5"] + row["empty"] > expected):
                return None
            result[group] = {k: row[k] for k in (*keys, "median_ms", "n")}
        if "positive" in result:
            for k in ("top1", "top5", "evidence_line_hit5", "empty"):
                if result["positive"][k] != sum(result[g][k] for g in ("exact", "historical", "paraphrase") if g in result):
                    return None
        return result or None
    except (TypeError, KeyError, ValueError, OverflowError):
        return None


SERVICES = ("search", "discovery", "wikilinks", "tags", "mappings", "map", "dashboard",
            "history", "trends", "documents")
RULES = {
    "classified_pct": ("workload", -5, 0),
    "isolated_pct": ("workload", 5, 0),
    "links": ("workload", 5, .10),
    "duplicates": ("workload", 3, .10),
    "skipped": ("workload", 1, 0),
    "useful_pct": ("sample", -5, 0),
    "lost_useful": ("sample", 1, 0),
    "top1_pct": ("retrieval", -5, 0),
    "top5_pct": ("retrieval", -5, 0),
    "citation_pct": ("retrieval", -5, 0),
    "false_positives": ("retrieval", 1, 0),
    "retrieval_ms": ("retrieval", 250, .25),
    **{name + "_ms": ("workload", 250, .25) for name in SERVICES},
}


def compare(current, previous):
    """Positive thresholds flag increases. Negative thresholds flag decreases."""
    if not isinstance(previous, dict) or previous.get("protocol") != current["protocol"]:
        return {"state": "no_compatible_report", "deltas": {}, "regressions": []}
    keys, old = previous.get("binding"), previous.get("metrics")
    if not isinstance(keys, dict) or not isinstance(old, dict) or previous.get("valid") is not True:
        return {"state": "invalid_prior", "deltas": {}, "regressions": []}
    deltas, regressions, skipped = {}, [], []
    for metric, (domain, threshold, relative) in RULES.items():
        value = current["metrics"].get(metric)
        before = old.get(metric)
        if (not current["valid"] or not current["binding"].get(domain)
                or keys.get(domain) != current["binding"][domain]
                or not number(value) or not number(before)):
            skipped.append(metric)
            continue
        delta = round(value - before, 3)
        deltas[metric] = delta
        if (delta if threshold > 0 else -delta) >= max(abs(threshold), before * relative):
            regressions.append(metric)
    return {"state": "compared" if deltas else "incompatible", "deltas": deltas,
            "regressions": regressions, "not_compared": skipped}


def summarize(report, binding, inputs):
    metrics, unavailable, recommendations = {}, [], []
    def observations(phase):
        return {name: {k: v for k, v in row.items() if k != "ms"}
                for name, row in report["services"][phase].items()}

    consistent = observations("cold") == observations("warm")
    if not consistent:
        unavailable.append("stable_counts")
    valid = (consistent and report["ok"] and not report["diagnostics"]["missing_roots"]
             and report["services"]["warm"]["dashboard"].get("complete_scope") is True)
    warm = report["services"]["warm"]
    for name in SERVICES:
        row = warm[name]
        if row["state"] in base.SUCCESS:
            metrics[name + "_ms"] = row["ms"]
        else:
            unavailable.append(name)

    def percent(key, count, total):
        if total:
            metrics[key] = round(100 * count / total, 2)
        else:
            unavailable.append(key)

    mapping = warm["mappings"]
    if "covered" in mapping:
        percent("classified_pct", mapping["covered"], mapping["scanned"])
        metrics["unclassified"] = mapping["scanned"] - mapping["covered"]
        metrics["potential_gain"] = mapping["potential_gain"]
    dash = warm["dashboard"]
    if "nodes" in dash:
        metrics.update({k: v for k, v in dash.items() if k not in ("state", "ms", "complete_scope")})
        percent("isolated_pct", dash["isolated"], dash["nodes"] - dash["skipped"])
    graph = warm["map"]
    if "retained_useful" in graph and binding.get("sample"):
        good = graph["retained_useful"]
        total = good + graph["retained_series"] + graph["retained_recurring"]
        percent("useful_pct", good, total)
        metrics["lost_useful"] = graph["sample_useful"] - good
    else:
        unavailable.append("connection_judgments")

    scores = retrieval(inputs.get("context"), binding.get("retrieval"), inputs.get("plan"))
    if not valid:
        scores = None
    if scores and "positive" in scores:
        pos = scores["positive"]
        for key, field in (("top1_pct", "top1"), ("top5_pct", "top5"), ("citation_pct", "evidence_line_hit5")):
            percent(key, pos[field], pos["n"])
        metrics["retrieval_ms"] = pos["median_ms"]
    else:
        unavailable.append("retrieval")
    if scores and "negative" in scores:
        neg = scores["negative"]
        metrics["false_positives"] = neg["n"] - neg["correct_empty"]
    else:
        unavailable.append("negative_controls")

    result = {"protocol": "quality-v1-" + report["mode"], "valid": valid, "binding": binding,
              "metrics": metrics, "unavailable": unavailable, "retrieval": scores}
    comparison = compare(result, inputs.get("previous"))
    if not valid:
        unavailable.append("complete_assessment")
        recommendations.append("Restore complete, stable evidence before comparing releases.")
    else:
        if comparison["regressions"]:
            recommendations.append("Repeat flagged checks in isolation before attributing regressions.")
        if metrics.get("false_positives") or metrics.get("citation_pct", 100) < 90 or metrics.get("top1_pct", 100) < 80:
            recommendations.append("Review missed citations and rerank direct matches against frozen questions.")
        if metrics.get("useful_pct", 100) < 80 or metrics.get("lost_useful"):
            recommendations.append("Review recurring vocabulary and series matches before expanding connections.")
        if metrics.get("classified_pct", 100) < 80:
            recommendations.append("Review overlapping tag mappings and measure distinct coverage before approval.")
        if metrics.get("links"):
            recommendations.append("Review recurring link causes by reason before editing sources.")
        if metrics.get("repair_candidates"):
            recommendations.append("Preview eligible repairs individually and verify the destination.")
        if any(metrics.get(name + "_ms", 0) >= 2000 for name in SERVICES):
            recommendations.append("Profile slow warm calls without weakening freshness checks.")
        if unavailable:
            recommendations.append("Collect missing evidence separately before drawing conclusions about those areas.")
    result.update(comparison=comparison, recommendations=recommendations, assessment=report)
    return result


def run(live, inputs):
    if live:
        return summarize(*collect(None, inputs), inputs)
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        base.fixture(home)
        with patch.object(Path, "home", return_value=home):
            return summarize(*collect(home, inputs), inputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--evidence-stdin", action="store_true")
    args = parser.parse_args()
    try:
        inputs = {}
        if args.evidence_stdin:
            raw = sys.stdin.buffer.read(2**21 + 1)
            if len(raw) > 2**21:
                raise ValueError
            inputs = json.loads(raw.decode("utf-8-sig"))
        with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
            result = run(args.live, inputs)
        output = json.dumps(result, allow_nan=False, sort_keys=True, indent=2)
    except Exception:
        print('{"valid": false, "state": "assessment_failed"}')
        return 1
    print(output)
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
