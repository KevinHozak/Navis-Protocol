import asyncio
import concurrent.futures
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services import ai_benchmark as benchmark, online_ai


@pytest.fixture(autouse=True)
def synthetic_review_dates(monkeypatch):
    # Synthetic rates stay fresh; explicit stale-price tests override this fixture.
    today = online_ai.datetime.now(online_ai.timezone.utc).date().isoformat()
    monkeypatch.setattr(online_ai, "PRICE_REVIEW_DATE", today)



@pytest.fixture
def guard(tmp_path, monkeypatch):
    paths = (tmp_path / "settings.json", tmp_path / "usage.sqlite3")
    monkeypatch.setattr(online_ai, "_paths", lambda: paths)
    monkeypatch.setenv("GEMINI_API_KEY", "secret-test-key")
    online_ai.configure({"enabled": True, "monthly_budget_usd": 1})
    return paths


def test_plan_is_bounded_and_never_reads_vault_or_key(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("No configuration/ledger access during planning")
    monkeypatch.setattr(online_ai, "_paths", forbidden)
    plan = benchmark.plan()
    assert plan["requests_per_model"] == 6
    assert plan["maximum_online_cost_usd"] is None
    assert plan["experiment_limit_usd"] == .05
    assert plan["candidate"]["endpoint"] == "wafer/us"
    assert plan["production_activation"] is False
    assert len(plan["prompt_set_sha256"]) == 64


@pytest.mark.parametrize("repeats,limit", [(1, .05), (4, .05), (2, float("nan")), (2, .11), (2, 0.0)])
def test_bad_run_limits_rejected(repeats, limit):
    with pytest.raises(online_ai.OnlineAIError):
        benchmark.plan(repeats, limit)


def sample_historical_price():
    today = online_ai.datetime.now(online_ai.timezone.utc).date().isoformat()
    return online_ai.Pricing("fixture/pricing", .25, 1.50, today)


def test_shared_monthly_cap_is_atomic_across_models_and_features(guard):
    online_ai.configure({"monthly_budget_usd": .01})
    def reserve(index):
        try:
            if index % 2:
                return online_ai._reserve("synthetic_benchmark", 100, pricing=sample_historical_price(), output_limit=512, cap_fraction=.95)
            return online_ai._reserve("neural_chat", 100)
        except online_ai.OnlineAIError:
            return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(reserve, range(24)))
    assert any(results)
    assert online_ai.diagnostics()["month_to_date_reserved_usd"] <= .01
    conn = sqlite3.connect(guard[1])
    assert set(row[0] for row in conn.execute("SELECT model FROM usage")) <= {online_ai.MODEL, sample_historical_price().model}
    conn.close()


def test_candidate_usage_settles_at_its_own_price(guard):
    price = sample_historical_price()
    identifier, reserved = online_ai._reserve("synthetic_benchmark", 100, pricing=price, output_limit=512)
    online_ai._settle(identifier, reserved, SimpleNamespace(prompt_token_count=10, candidates_token_count=20, thoughts_token_count=5), pricing=price)
    conn = sqlite3.connect(guard[1])
    row = conn.execute("SELECT estimated_cost_usd,model,state FROM usage").fetchone()
    conn.close()
    assert row[0] == pytest.approx(.000040)
    assert row[1:] == (price.model, "settled")


def test_automated_rubric_rejects_wrong_types_facts_and_prose():
    task = benchmark.TASKS[0]
    assert sum(benchmark.rubric(task, task.expected_json).values()) == 3
    assert benchmark.rubric(task, '{"total":false,"unit":"bolts"}')["schema"] == 0
    assert benchmark.rubric(task, '{"total":20,"unit":"bolts"}')["correctness"] == 0
    assert sum(benchmark.rubric(task, 'Here is your answer: ' + task.expected_json).values()) == 0


@pytest.mark.parametrize("enable_online", [False, True])
def test_execution_is_blocked_before_ledger_access(enable_online, monkeypatch):
    def forbidden():
        raise AssertionError("Disabled benchmark must not access the ledger")
    monkeypatch.setattr(online_ai, "_db", forbidden)
    with pytest.raises(online_ai.OnlineAIError, match="synthetic benchmark grant"):
        asyncio.run(benchmark.run(enable_online=enable_online))


def test_benchmark_cli_rejects_reports_inside_vault(tmp_path, monkeypatch, capsys):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import benchmark_ai
    monkeypatch.setenv("NAVIS_ROOT", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["benchmark_ai", "--run-local", "--output", str(tmp_path / "report.json")])
    assert benchmark_ai.main() == 1
    assert "outside the Vault" in capsys.readouterr().err
    assert not (tmp_path / "report.json").exists()
