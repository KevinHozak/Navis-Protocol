"""Disposable search quality fixtures. No configured Vault required."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import benchmark_retrieval as bench


def case(kind="exact", judge="agent", name="one"):
    return {"id": name, "kind": kind, "judge": judge, "question": "Where is the orchard?",
            "query": "orchard" if kind != "negative" else "unicorn",
            "evidence": [] if kind == "negative" else [
                {"path": "Journal/fixture.md", "line": 2, "sha256": "a" * 64}]}


def row(rank=1, generation="A", ms=10):
    matches = [{"path": f"Library/{n}.md"} for n in range(min(rank, 5))]
    if 1 <= rank <= 5:
        matches[-1] = {**case()["evidence"][0], "start_line": 1, "end_line": 2}
    return {"status": "ok", "truncated": rank > 5, "data": {"matches": matches},
            "coverage": {"index_state": "current", "unvalidated_roots": [], "generation": generation}}, ms


@pytest.mark.parametrize("rank", range(7))
def test_rank_and_cutoff(rank):
    group = bench.score([case()], [row(rank)])["agent"]
    assert group["positive"] == group["exact"]
    assert group["positive"]["top1"] == int(rank == 1)
    assert group["positive"]["top5"] == int(1 <= rank <= 5)
    assert group["positive"]["empty"] == int(rank == 0)


def test_evidence_is_distinct_from_source_rank():
    response, ms = row()
    response["data"]["matches"][0]["end_line"] = 1
    stats = bench.score([case()], [(response, ms)])["agent"]["exact"]
    assert stats["top1"] == 1 and stats["evidence_line_hit5"] == 0
    response["data"]["matches"][0]["sha256"] = "b" * 64
    with pytest.raises(ValueError):
        bench.score([case()], [(response, ms)])


def test_judges_negative_denominator_and_latency():
    cases = [case(), case(judge="human"), case("negative", name="two"),
             case("negative", name="three"), case("historical", name="four")]
    rows = [row(), row(0), row(0), row(1), row(2, ms=30)]
    result = bench.score(cases, rows)
    assert result["human"]["positive"]["top5"] == 0
    assert result["agent"]["positive"]["top5"] == 2
    assert result["agent"]["positive"]["median_ms"] == 20
    assert result["agent"]["negative"] == {"n": 2, "correct_empty": 1, "median_ms": 10}


@pytest.mark.parametrize("rows", [[], [row(), row()], [row(ms=-1)], [row(ms=float("nan"))]])
def test_partial_extra_and_bad_timings(rows):
    with pytest.raises(ValueError):
        bench.score([case()], rows)


@pytest.mark.parametrize("patch", [{"status": "stale"}, {"truncated": True},
                                    {"coverage": {"index_state": "current_for_scope"}}])
def test_failed_search_is_never_a_clean_negative(patch):
    response, ms = row(0)
    with pytest.raises(ValueError):
        bench.score([case("negative")], [({**response, **patch}, ms)])


def test_invalid_comparisons():
    with pytest.raises(ValueError):
        bench.score([case(), case(name="two")], [row(), row(generation="B")])
    for plan in ([], [case(), case()], [case(judge="unknown")], [dict(case(), evidence=[])],
                 [dict(case(), kind="negative")], [case(), dict(case(judge="human"), query="changed")]):
        with pytest.raises(ValueError):
            bench.validate(plan)


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    folder = root / "Journal"
    folder.mkdir(parents=True)
    note = folder / "fixture.md"
    note.write_bytes(b"# Meadow\r\norchard by a river\r\n")
    env = {"NAVIS_ROOT": str(root), "NAVIS_MCP_TIMEZONE": "America/Chicago",
           "NAVIS_MCP_ALLOWED_ROOTS": '["Journal"]', "NAVIS_MCP_STATE_DIR": str(tmp_path / "state")}
    monkeypatch.setattr(bench, "settings", lambda config: env.copy())
    bench.index.rebuild_index(bench.VaultPolicy.from_env(env), env["NAVIS_MCP_STATE_DIR"])
    item = case("paraphrase")
    item["evidence"][0]["sha256"] = hashlib.sha256(note.read_bytes()).hexdigest()
    return item, note, env


def test_real_search_and_private_output(pilot):
    item, note, env = pilot
    db = Path(env["NAVIS_MCP_STATE_DIR"]) / "vault-index.db"
    before = note.read_bytes(), db.read_bytes()
    plan = [item, case("negative", name="two")]
    result = bench.run(plan, None)
    assert result["results"]["agent"]["paraphrase"]["evidence_line_hit5"] == 1
    assert result["results"]["agent"]["negative"]["correct_empty"] == 1
    assert result["comparison_key"] == bench.run(plan, None)["comparison_key"]
    assert result["comparison_key"] != bench.run([item], None)["comparison_key"]
    assert before == (note.read_bytes(), db.read_bytes())
    for private in ("orchard", "Meadow", "fixture.md", "Journal", item["evidence"][0]["sha256"]):
        assert private not in json.dumps(result)


@pytest.mark.parametrize("mutation", ["source", "config"])
def test_mid_run_changes_fail_closed(pilot, monkeypatch, mutation):
    item, note, env = pilot
    original = bench.index.search_vault

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        if mutation == "config":
            env["NAVIS_MCP_ALLOWED_ROOTS"] = "[]"
        else:
            note.write_bytes(b"changed")
        return result

    monkeypatch.setattr(bench.index, "search_vault", changed)
    with pytest.raises(ValueError):
        bench.run([item], None)


def test_cli_failure_is_redacted():
    result = subprocess.run([sys.executable, bench.__file__], input=b"private fixture", capture_output=True)
    assert result.returncode and not result.stdout and b"private fixture" not in result.stderr
    assert b"No report" in result.stderr


def test_cli_with_disposable_config(pilot, tmp_path):
    item, _, env = pilot
    folder = tmp_path / ".codex"
    folder.mkdir()
    entry = str(tmp_path / "navis_vault_mcp.py")
    config = ['[mcp_servers.navis_vault_readonly]', f'args = [{json.dumps(entry)}]',
              'enabled_tools = ["search_vault"]', '[mcp_servers.navis_vault_readonly.env]']
    config.extend(f"{k} = {json.dumps(v)}" for k, v in env.items())
    (folder / "config.toml").write_text("\n".join(config), encoding="utf8")
    result = subprocess.run([sys.executable, bench.__file__], capture_output=True,
                            input=json.dumps([item]).encode(), check=True,
                            env={**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)})
    assert json.loads(result.stdout)["results"]["agent"]["positive"]["top1"] == 1
    assert b"fixture.md" not in result.stdout and not result.stderr


def test_evidence_checked_before_search(pilot, monkeypatch):
    item, _, _ = pilot
    monkeypatch.setattr(bench.index, "search_vault", lambda *a, **kw: pytest.fail("unexpected search"))
    item["evidence"][0]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        bench.run([item], None)


def test_context_benchmark_uses_same_evidence_and_comparison_key(pilot):
    item, note, env = pilot
    target = note.parent / "2026/03/2026-03-07.md"
    target.parent.mkdir(parents=True)
    note.rename(target)
    item["evidence"][0]["path"] = "Journal/2026/03/2026-03-07.md"
    bench.index.rebuild_index(bench.VaultPolicy.from_env(env), env["NAVIS_MCP_STATE_DIR"])
    plan = [item, case("negative", name="two")]
    baseline = bench.run(plan, None)
    context = bench.run(plan, None, context=True)
    assert baseline["method"] == "keyword" and context["method"] == "context"
    assert baseline["comparison_key"] == context["comparison_key"]
    assert context["results"]["agent"]["positive"]["evidence_line_hit5"] == 1
    assert context["results"]["agent"]["negative"]["correct_empty"] == 1
    assert "orchard" not in json.dumps(context)
