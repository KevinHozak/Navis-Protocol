"""Private assessment checks using only a disposable inventory."""
import json

import pytest

import assess_quality as quality
import assess_vault as base


def test_default_and_baseline():
    first = quality.run(False, {})
    second = quality.run(False, {"previous": first})
    assert first["valid"] and second["valid"]
    assert second["comparison"]["state"] == "compared"
    assert second["comparison"]["deltas"]["classified_pct"] == 0
    assert {"retrieval", "connection_judgments"} <= set(second["unavailable"])
    assert "Library/" not in json.dumps(second) and "wellness" not in json.dumps(second)


def test_review_evidence_excludes_uncertain_and_stale():
    data = {"nodes": [{}, {}, {}, {}], "edges": [{"a": 0, "b": i, "linkedFrom": []} for i in (1, 2, 3)],
            "clusters": {}, "generation": "g"}
    labels = {"generation": "g", "pairs": [[0, 1, "useful"], [0, 2, "series"], [0, 3, "uncertain"],
                                           [1, 3, "recurring"]]}
    counts = base.map_counts(data, labels)
    assert counts["retained_uncertain"] == counts["retained_series"] == counts["retained_useful"] == 1
    assert counts["retained_recurring"] == 0 and counts["sample_recurring"] == 1
    for patch in ({"generation": "stale"}, {"pairs": labels["pairs"] * 2},
                  {"pairs": [[0, 4, "useful"]]}, {"pairs": [[0, 1, "private-canary"]]}):
        assert "sample_useful" not in base.map_counts(data, {**labels, **patch})


def test_retrieval_requires_matching_method_inventory_and_consistent_counts():
    plan = [{"kind": "exact", "judge": "agent"}, {"kind": "negative", "judge": "agent"}]
    pos = dict(n=1, median_ms=10, top1=0, top5=1, evidence_line_hit5=1, empty=0, private="secret")
    groups = dict(positive=pos, exact=pos, negative=dict(n=1, median_ms=12, correct_empty=1))
    data = dict(method="context", comparison_key="key", results={"agent": groups})
    assert "secret" not in json.dumps(quality.retrieval(data, "key", plan))
    assert quality.retrieval(data, "key", plan)["positive"]["top5"] == 1
    for bad in (dict(data, method="keyword"), dict(data, comparison_key="other"), {}):
        assert quality.retrieval(bad, "key", plan) is None
    for value in (2, True, -1, .3, "secret"):
        pos["top5"] = value
        assert quality.retrieval(data, "key", plan) is None


def test_regressions_use_domain_keys_and_thresholds():
    old = dict(valid=True, protocol="quality-v1-live", binding=dict(workload="w", sample="s", retrieval="r"),
               metrics=dict(links=100, search_ms=2000, top1_pct=80, useful_pct=80, skipped=1))
    new = dict(old, metrics=dict(links=109, search_ms=2500, top1_pct=75, useful_pct=72, skipped=2))
    assert set(quality.compare(new, old)["regressions"]) == {"search_ms", "top1_pct", "useful_pct", "skipped"}
    different = dict(old, binding=dict(workload="different", sample="different", retrieval="r"))
    assert quality.compare(new, different)["regressions"] == ["top1_pct"]
    assert not quality.compare(new, dict(old, valid=False))["deltas"]
    assert not quality.compare(dict(new, valid=False), old)["deltas"]
    assert not quality.compare(new, dict(old, protocol="legacy"))["deltas"]


@pytest.mark.parametrize("reason", ["partial", "failed", "drift"])
def test_unstable_runs_do_not_make_recommendations(reason):
    data = quality.run(False, {})
    report = data["assessment"]
    if reason == "partial":
        report["diagnostics"]["missing_roots"] = 1
    elif reason == "drift":
        report["services"]["cold"]["dashboard"]["links"] += 1
    else:
        report["ok"] = False
    result = quality.summarize(report, data["binding"], {"previous": data})
    assert not result["valid"] and not result["comparison"]["deltas"]
    assert len(result["recommendations"]) == 1


def test_dashboard_reasons_are_aggregate_only():
    data = dict(nodes=[], duplicates=[], isolated=[], untagged=[], skipped=[], missing=[],
                links=[{"kind": "attachment"}, {"kind": "unsupported"}, {"ambiguous": True}, {}],
                causes=["private"] * 4, repairable=[])
    result = base.dashboard(data)
    assert all(result[key] == 1 for key in ("attachments", "unsupported", "ambiguous", "unresolved"))
    assert "private" not in json.dumps(result)
