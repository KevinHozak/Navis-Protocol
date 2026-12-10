"""Historical ledger and approval rules retained by the Portal adapter."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json

import pytest

from services import openrouter_provider as accounting
from services.ai_provider import ENDPOINT, MODEL


@pytest.fixture
def policy(tmp_path, monkeypatch):
    path = tmp_path / "budget.json"
    route = {
        "enabled": True, "model": MODEL, "provider": ENDPOINT,
        "reviewed_model": MODEL, "reviewed_provider": ENDPOINT,
        "pricing_reviewed": datetime.now(timezone.utc).date().isoformat(),
        "input_usd_per_million": 1, "output_usd_per_million": 10,
        "request_budget_usd": .1, "daily_budget_usd": .025,
        "max_input_chars": 1000, "max_output_tokens": 500, "timeout_seconds": 10,
    }
    config = {"enabled": True, "allow_vault_content": True, "allow_background": False,
              "daily_budget_usd": .025, "features": {"brief": route, "banter": dict(route)}}
    path.write_text(json.dumps(config))
    monkeypatch.setenv("NAVIS_OPENROUTER_CONFIG", str(path))
    assert accounting._config() == (path, config)
    return path, config, route


@pytest.mark.parametrize("setting", ["model", "provider", "price", "feature", "privacy", "background"])
def test_route_policy_requires_review_before_reservation(policy, setting):
    path, config, route = policy
    if setting == "model":
        route["model"] = "fixture/different-version"
    elif setting == "provider":
        route["provider"] = "different-endpoint"
    elif setting == "price":
        route["pricing_reviewed"] = "2000-01-01"
    elif setting == "feature":
        route["enabled"] = False
    elif setting == "privacy":
        config["allow_vault_content"] = False
    with pytest.raises(accounting.OpenRouterError):
        accounting._route(config, "brief", background=setting == "background")
    assert not path.with_suffix(".usage.sqlite3").exists()


def test_per_request_cap_denies_before_reservation(policy):
    path, config, route = policy
    route["request_budget_usd"] = .000001
    with pytest.raises(accounting.OpenRouterError, match="request exceeds"):
        accounting._reserve(path, config, route, "brief", 100)
    assert not path.with_suffix(".usage.sqlite3").exists()


def test_unresolved_historical_cost_blocks_other_workflows(policy):
    path, config, route = policy
    request, cost = accounting._reserve(path, config, route, "brief", 100)
    assert cost > 0
    accounting._finish(path, request)
    with pytest.raises(accounting.OpenRouterError, match="unknown cost"):
        accounting._reserve(path, config, route, "banter", 100)


def test_daily_budget_is_shared_across_workflows(policy):
    path, config, route = policy
    request, cost = accounting._reserve(path, config, route, "brief", 100)
    accounting._finish(path, request, cost=cost, state="settled")
    config["daily_budget_usd"] = cost
    with pytest.raises(accounting.OpenRouterError, match="daily budget"):
        accounting._reserve(path, config, route, "banter", 100)


def test_concurrent_calls_cannot_race_a_pending_reservation(policy):
    path, config, route = policy

    def reserve(_):
        try:
            return accounting._reserve(path, config, route, "brief", 100)
        except accounting.OpenRouterError:
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(reserve, range(8)))
    assert len([result for result in results if result is not None]) == 1
