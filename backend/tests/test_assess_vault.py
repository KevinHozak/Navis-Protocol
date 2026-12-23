"""All tests, including --live, use disposable sources and configuration."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

import assess_vault as benchmark


@pytest.fixture
def configured(tmp_path, monkeypatch):
    benchmark.fixture(tmp_path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    env = benchmark.settings(tmp_path / benchmark.wikilinks.CONFIG)
    benchmark.index.rebuild_index(benchmark.VaultPolicy.from_env(env), env["NAVIS_MCP_STATE_DIR"])
    return tmp_path


def files(home):
    return {p.relative_to(home): p.read_bytes() for p in home.rglob("*") if p.is_file()}


def stable(data):
    return {k: stable(v) for k, v in data.items() if k != "ms" and not k.endswith("_ms")} \
        if isinstance(data, dict) else data


def test_default_is_repeatable_and_scored():
    def call():
        result = subprocess.run([sys.executable, "-B", benchmark.__file__], capture_output=True,
                                text=True, check=True, timeout=60)
        assert not result.stderr
        assert "Library" not in result.stdout and "sleep" not in result.stdout
        return json.loads(result.stdout)

    report = call()
    assert stable(report) == stable(call())
    assert report["mode"] == "synthetic" and report["quality_pass"] and report["sources_unchanged"]
    diagnostics = report["diagnostics"]
    assert diagnostics["notes"] == diagnostics["clean_build_extractions"] == 4
    assert diagnostics["unchanged_rebuild_extractions"] == 0
    cold, warm = report["services"]["cold"], report["services"]["warm"]
    assert stable(cold) == stable(warm)
    assert len(cold) == 10 and all(row["ms"] >= 0 and row["state"] == "ready" for row in cold.values())
    assert cold["dashboard"]["links"] == cold["documents"]["hits"] == 1
    assert cold["history"]["suggestions"] and cold["trends"]["with_date_fields"]


def test_live_read_only_and_redacted(configured, monkeypatch, capsys):
    before = files(configured)
    monkeypatch.setattr(benchmark.index, "rebuild_index", lambda *a, **kw: pytest.fail("live rebuild"))
    monkeypatch.setattr(sys, "argv", ["assessment", "--live"])
    assert benchmark.main() == 0
    output = capsys.readouterr()
    report = json.loads(output.out)
    assert not output.err and report["mode"] == "live" and report["stable_index"]
    assert report["quality_pass"] is None and "clean_build_ms" not in report["diagnostics"]
    assert files(configured) == before
    for secret in ("Private", "Guide", "Missing", "sleep", "Library", "Journal", "2025", "wellness"):
        assert secret not in json.dumps(stable(report))


def test_changed_generation_and_failure_are_visible(configured, monkeypatch):
    original = benchmark.services

    def replace_index(policy, state, *args):
        result = original(policy, state, *args)
        benchmark.index.rebuild_index(policy, state)
        return result

    def fail(*args):
        raise RuntimeError("private-canary")

    monkeypatch.setattr(benchmark, "services", replace_index)
    monkeypatch.setattr(benchmark.discovery, "discover", fail)
    report = benchmark.run(True)
    assert report["sources_unchanged"] and not report["stable_index"] and not report["ok"]
    assert report["failed_calls"] == 2 and "private-canary" not in json.dumps(report)


@pytest.mark.parametrize("path", [benchmark.DAY, "Library/reference.txt"])
def test_same_length_mutation_detected(configured, monkeypatch, path):
    original = benchmark.services
    file = configured / "vault" / path

    def mutate(*args):
        result = original(*args)
        file.write_bytes(b"x" * len(file.read_bytes()))
        return result

    monkeypatch.setattr(benchmark, "services", mutate)
    report = benchmark.run(True)
    assert report["sources_unchanged"] is False and not report["ok"]


def test_missing_attachment_cannot_pass_integrity(configured):
    (configured / "vault/Library/reference.txt").unlink()
    report = benchmark.run(True)
    assert report["sources_unchanged"] is None and not report["ok"]
    assert report["services"]["cold"]["documents"]["failed"] == 1


def test_abbreviated_live_flag_rejected(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["assessment", "--li"])
    monkeypatch.setattr(benchmark, "run", lambda *a: pytest.fail("unexpected access"))
    with pytest.raises(SystemExit) as error:
        benchmark.main()
    assert error.value.code == 2


def test_setup_errors_never_echo_secrets(monkeypatch, capsys):
    def fail(*args):
        print("private-canary", file=sys.stderr)
        raise OSError("private-canary")

    monkeypatch.setattr(sys, "argv", ["assessment", "--live"])
    monkeypatch.setattr(benchmark, "run", fail)
    assert benchmark.main() == 1
    output = capsys.readouterr()
    assert not output.err and "private-canary" not in output.out
    assert json.loads(output.out)["sources_unchanged"] is None


def test_stale_index_is_reported_without_repair(configured):
    (configured / "vault" / benchmark.DAY).write_text("Edited after indexing")
    before = files(configured)
    report = benchmark.run(True)
    assert report["sources_unchanged"] and report["failed_calls"] and not report["ok"]
    assert report["services"]["cold"]["map"]["state"] == "stale"
    assert files(configured) == before


def test_unexpected_service_text_is_never_forwarded():
    result = benchmark.measure(lambda: {"state": "ready"}, lambda d: {"notes": "private-canary"})
    assert result["state"] == "error" and "private-canary" not in json.dumps(result)


def test_dashboard_backlog_is_aggregate_and_checks_alignment():
    data = dict(state="ready", nodes=[{}], links=[{}, {}, {}], duplicates=[], isolated=[], untagged=[],
                skipped=[], repairable=[1], causes=["private-canary", "other", "private-canary"], missing=True)
    report = benchmark.measure(lambda: data, benchmark.dashboard)
    assert report["repair_candidates"] == 1 and report["manual_links"] == 2
    assert report["recurring_causes"] == 1 and report["links_with_recurring_cause"] == 2
    assert not report["complete_scope"] and "private-canary" not in json.dumps(report)
    for patch in ({"causes": []}, {"repairable": [3]}, {"repairable": [1, 1]}):
        failed = benchmark.measure(lambda: {**data, **patch}, benchmark.dashboard)
        assert failed["state"] == "error" and "manual_links" not in failed
