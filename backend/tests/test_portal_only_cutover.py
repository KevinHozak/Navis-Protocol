"""Offline tests for denying legacy inference and enforcing the Portal route pin."""
import asyncio
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from services import ai_benchmark, ai_provider, online_ai, openrouter_provider, portal_bootstrap


@pytest.mark.parametrize("feature", ai_provider.FEATURES)
def test_legacy_environment_cannot_enable_direct_inference(feature, monkeypatch):
    monkeypatch.delenv("NAVIS_PORTAL_ENABLED", raising=False)
    monkeypatch.setenv("NAVIS_AI_PROVIDER", "ollama")
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic")
    with pytest.raises(ai_provider.ProviderError, match="Portal"):
        asyncio.run(ai_provider.get_provider().generate("fictional input", feature=feature))


def test_direct_and_benchmark_entry_points_deny_execution():
    with pytest.raises(online_ai.OnlineAIError, match="Direct Gemini"):
        asyncio.run(online_ai.generate("fictional input", feature="forge"))
    with pytest.raises(openrouter_provider.OpenRouterError, match="Direct OpenRouter"):
        asyncio.run(openrouter_provider.OpenRouterProvider().generate("fictional input"))
    with pytest.raises(online_ai.OnlineAIError, match="synthetic benchmark grant"):
        asyncio.run(ai_benchmark.run(enable_online=True))
    assert ai_benchmark.plan()["candidate"]["endpoint"] == "wafer/us"


@pytest.mark.parametrize(("change", "expected"), [
    ({}, None),
    ({"canonical_model_id": "different/model"}, "PORTAL_KIMI_ROUTE_REQUIRED"),
    ({"endpoint_tag": "relace/fp4"}, "PORTAL_KIMI_ROUTE_REQUIRED"),
    ({"privacy_class": "deny_zdr_allow_safety_retention"}, "PORTAL_KIMI_ROUTE_REQUIRED"),
    ({"data_class": "public"}, "PORTAL_FORGE_POLICY_UNAPPROVED"),
    ({"pre_dispatch_alternate": {"endpoint_tag": "relace/fp4"}}, "PORTAL_FORGE_POLICY_UNAPPROVED"),
])
def test_forge_requires_exact_committed_protocol_route(monkeypatch, change, expected):
    profile = {
        "canonical_model_id": ai_provider.MODEL,
        "endpoint_tag": ai_provider.ENDPOINT,
        "portal_state": "synthetic-state",
        "alias": "fixture",
        "commitment": "test-digest",
    }
    policy = {**profile, "privacy_class": "deny_zdr", "data_class": "private_text", **change}

    def commitment(_cfg, app_id, alias):
        assert (app_id, alias) == ("navis-protocol-forge", "fixture")
        return policy, "test-digest"

    modules = {
        "portal_gateway.service": SimpleNamespace(config=lambda _state: {}),
        "portal_gateway.commitment": SimpleNamespace(commitment=commitment),
    }
    monkeypatch.setattr(portal_bootstrap, "importlib", SimpleNamespace(import_module=modules.__getitem__))
    assert portal_bootstrap.forge_route_blocker(profile) == expected
    if expected is None:
        stale = {**profile, "commitment": "other"}
        assert portal_bootstrap.forge_route_blocker(stale) == "PORTAL_FORGE_COMMITMENT_CHANGED"


def test_dedicated_banter_profile_is_manual_only(monkeypatch, tmp_path):
    manual = tmp_path / "banter.json"
    monkeypatch.setenv("NAVIS_BANTER_PORTAL_PROFILE", str(manual))
    monkeypatch.setenv("NAVIS_PORTAL_ENABLED", "1")
    monkeypatch.setenv("NAVIS_PORTAL_TEXT_PROFILES", str(tmp_path))
    assert portal_bootstrap.profile_path("banter") == manual
    assert portal_bootstrap.profile_path("banter", background=True) is None
    deepseek, parasail = portal_bootstrap.DEEPSEEK_ROUTE
    assert portal_bootstrap.route_blocker(
        {"canonical_model_id": deepseek, "endpoint_tag": parasail, "host_mode": "protocol-banter"},
        "navis-protocol-banter-background",
    ) == "PORTAL_KIMI_ROUTE_REQUIRED"


@pytest.mark.parametrize(("feature", "background", "outcome"), [
    ("banter", True, "settled"),
    ("brief", False, "settled"),
    ("holocron", False, "settled"),
    ("holocron", False, "deepseek_dedicated"),
    ("holocron", False, "deepseek_outside_scope"),
    ("neural_chat", False, "settled"),
    ("neural_chat", False, "desktop"),
    ("neural_chat", False, "wrong_endpoint"),
    ("neural_chat", False, "missing_consent"),
    ("neural_chat", False, "budget"),
    ("neural_chat", False, "not_admitted"),
    ("neural_chat", False, "unknown"),
    ("neural_chat", False, "deepseek"),
    ("neural_chat", False, "deepseek_dedicated"),
    ("neural_chat", False, "deepseek_wrong_host"),
    ("neural_chat", False, "deepseek_wrong_model"),
    ("neural_chat", False, "deepseek_budget_mismatch"),
    ("brief", False, "deepseek_outside_scope"),
    ("brief", False, "deepseek_dedicated"),
    ("brief", False, "deepseek_wrong_host"),
    ("polish", False, "settled"),
    ("polish", False, "deepseek_dedicated"),
    ("polish", False, "deepseek_outside_scope"),
    ("reid", False, "settled"),
    ("warroom", False, "settled"),
    ("warroom", False, "deepseek_dedicated"),
    ("warroom", False, "deepseek_wrong_host"),
    ("warroom", False, "deepseek_outside_scope"),
    ("reid", False, "deepseek_dedicated"),
    ("reid", False, "deepseek_wrong_host"),
    ("reid", False, "deepseek_outside_scope"),
    ("banter", False, "settled"),
    ("banter", True, "disabled"),
    ("brief", False, "not_admitted"),
    ("brief", False, "unknown"),
])
def test_workflow_dispatch_uses_scoped_portal_and_keeps_budget(tmp_path, monkeypatch, feature, background, outcome):
    dedicated = outcome in {"deepseek_dedicated", "deepseek_wrong_host"}
    dedicated_root = tmp_path / portal_bootstrap.DEDICATED_TEXT_ROOTS.get(feature, "unused-portal")
    profiles = dedicated_root / "profiles" if dedicated else tmp_path
    app_feature = feature + "-background" if background else feature
    slug = app_feature.replace("_", "-")
    app_id = f"navis-protocol-{slug}"
    model, endpoint = (
        portal_bootstrap.DEEPSEEK_ROUTE if outcome.startswith("deepseek")
        else (ai_provider.MODEL, ai_provider.ENDPOINT)
    )
    profile = {
        "schema_version": 2, "host_mode": f"protocol-{slug}" if dedicated else "shared", "feature": app_feature,
        "app_key_target": f"Navis-Portal/Protocol/{app_id}/fixture",
        "portal_state": str(dedicated_root / "portal-state" if outcome == "deepseek_dedicated" else tmp_path / "state"),
        "portal_release_id": "a" * 64,
        "alias": "approved", "commitment": "b" * 64,
        "canonical_model_id": model, "endpoint_tag": endpoint,
    }
    release = dedicated_root / "portal-releases" / "release" if dedicated else tmp_path / "release"
    host_doc = {"state": profile["portal_state"], "release": str(release), "release_id": "a" * 64}
    status = {"state": "running", "release_id": "a" * 64, "generation": "c" * 32, "service": {"port": 8765}}
    owner = {"pid": 100}
    budget = profiles / f"{slug}-budget.json" if dedicated else tmp_path / "budget.json"
    profiles.mkdir(parents=True, exist_ok=True)
    limits = {
        "enabled": True, "model": model, "provider": endpoint,
        "reviewed_model": model, "reviewed_provider": endpoint,
        "pricing_reviewed": datetime.now(timezone.utc).date().isoformat(),
        "input_usd_per_million": 1, "output_usd_per_million": 10, "daily_budget_usd": .05,
        "request_budget_usd": .01, "max_input_chars": 400, "max_output_tokens": 100, "timeout_seconds": 5,
    }
    if outcome == "budget":
        limits["request_budget_usd"] = .000001
    if outcome == "deepseek_budget_mismatch":
        limits.update(model=ai_provider.MODEL, reviewed_model=ai_provider.MODEL,
                      provider=ai_provider.ENDPOINT, reviewed_provider=ai_provider.ENDPOINT)
    policy = {"enabled": True, "allow_vault_content": outcome != "missing_consent", "allow_background": outcome != "disabled",
              "features": {feature: limits}, "daily_budget_usd": .05}
    calls = []

    class Rejected(Exception):
        code = "FIXTURE_DENIAL"

        def __init__(self, kind):
            self.kind = kind

    def complete(operation, prompt, **options):
        assert len(operation) == 32
        if feature == "neural_chat":
            assert prompt == "model: Synthetic history\nuser: Synthetic prompt"
            assert "Fixture persona lore" in options["system"]
        else:
            assert prompt == "Synthetic prompt"
        calls.append(operation)
        assert options["commitment"] == profile["commitment"] and options["alias"] == "approved"
        assert options["ceiling_usd_micros"] > 0
        if outcome not in {"settled", "desktop", "deepseek", "deepseek_dedicated", "deepseek_wrong_model"}:
            raise Rejected(outcome)
        settled_model = ai_provider.MODEL if outcome == "deepseek_wrong_model" else model
        return SimpleNamespace(cost_usd="0.0001", model=settled_model, finish_reason="stop", text="Fixture result")

    def client(port, key, *, peer_verifier):
        assert port == 8765 and key == "fixture-key" and callable(peer_verifier)
        return SimpleNamespace(complete=complete)

    def reviewed(**kwargs):
        assert kwargs == ({"_root": dedicated_root} if dedicated else {})
        return nullcontext(host_doc)

    modules = {
        "portal_gateway.host_profile": SimpleNamespace(reviewed=reviewed, paths=lambda **_: {}),
        "portal_gateway.background_host": SimpleNamespace(status=lambda **_: status,
            _record=lambda *_: {"host": owner, "generation": status["generation"]}),
        "portal_gateway.host_native": SimpleNamespace(process_handle=lambda identity: nullcontext(identity),
            canonical_root=lambda: tmp_path / "NavisFabrica-Portal"),
        "portal_gateway.service": SimpleNamespace(config=lambda _: object(), discover=lambda *_args, **_kwargs: {
            "readiness": {"ready": True}, "service": status["service"]}),
        "portal_gateway.commitment": SimpleNamespace(commitment=lambda _cfg, app, alias: (
            {"canonical_model_id": model,
             "endpoint_tag": "relace/fp4" if outcome == "wrong_endpoint" else endpoint,
             "privacy_class": "deny_zdr", "data_class": "private_text", "workflow_id": app},
            profile["commitment"]) if (app, alias) == (app_id, "approved") else pytest.fail("wrong workflow grant")),
        "portal_gateway.credentials": SimpleNamespace(WindowsCredentialBroker=lambda: SimpleNamespace(
            read=lambda target: b"fixture-key" if target == profile["app_key_target"] else None)),
        "portal_client": SimpleNamespace(PortalClient=client, Operation=str, ClientError=Rejected),
    }
    monkeypatch.setenv("NAVIS_PORTAL_ENABLED", "1")
    monkeypatch.setenv("NAVIS_PORTAL_TEXT_PROFILES", str(tmp_path))
    selector = f"NAVIS_{feature.upper()}_PORTAL_PROFILE"
    if dedicated:
        monkeypatch.setenv(selector, str(profiles / f"{feature}.json"))
    else:
        monkeypatch.delenv(selector, raising=False)
    monkeypatch.setattr(portal_bootstrap, "_load_adapter", lambda path: (
        (profile, release, None) if Path(path).stem == app_feature else pytest.fail("wrong workflow profile")))
    monkeypatch.setattr(portal_bootstrap, "verify_private_path", lambda _path: None)
    monkeypatch.setattr(portal_bootstrap, "importlib", SimpleNamespace(import_module=modules.__getitem__))
    def read_budget(path=None):
        assert path == (budget if dedicated else None)
        return budget, policy

    monkeypatch.setattr(openrouter_provider, "_config", read_budget)

    vault = tmp_path / "vault"
    if feature == "neural_chat":
        monkeypatch.setenv("NAVIS_ROOT", str(vault))
        profile_dir = vault / "Companions" / "Aster"
        profile_dir.mkdir(parents=True)
        (profile_dir / "Profile.md").write_text("Fixture persona lore", encoding="utf-8")

    def generate():
        if feature == "neural_chat":
            from services.conversation_service import dispatch
            from fastapi import HTTPException
            import main
            request = {"message": "Synthetic prompt", "persona": "Aster",
                       "history": [{"role": "assistant", "content": "Synthetic history"}]}
            if outcome == "desktop":
                return asyncio.run(dispatch(vault, "neural_chat", request))["response"]
            monkeypatch.setattr(main, "NAVIS_ROOT", str(vault))
            try:
                return asyncio.run(main.neural_chat(main.NeuralChatRequest(**request)))["response"]
            except HTTPException as error:
                assert error.status_code == 503
                raise ai_provider.ProviderError(error.detail) from None
        return asyncio.run(ai_provider.get_provider().generate(
            "Synthetic prompt", feature=feature, background=background))

    if feature == "brief" and outcome == "deepseek_dedicated":
        with pytest.raises(ai_provider.ProviderError, match="numbered note and brief instructions exceed the 400-byte limit"):
            asyncio.run(ai_provider.get_provider().generate("🌿" * 101, feature="brief"))
        assert calls == [] and not budget.with_suffix(".usage.sqlite3").exists()
    if feature == "polish" and outcome == "deepseek_dedicated":
        with pytest.raises(ai_provider.ProviderError, match="draft and editing instructions exceed the 400-byte limit"):
            asyncio.run(ai_provider.get_provider().generate("🌿" * 101, feature="polish"))
        assert calls == [] and not budget.with_suffix(".usage.sqlite3").exists()

    if outcome in {"settled", "desktop", "deepseek", "deepseek_dedicated"}:
        assert generate() == "Fixture result"
    else:
        with pytest.raises(ai_provider.ProviderError):
            generate()
    if outcome in {"disabled", "wrong_endpoint", "missing_consent", "budget",
                   "deepseek_budget_mismatch", "deepseek_outside_scope", "deepseek_wrong_host"}:
        assert calls == [] and not budget.with_suffix(".usage.sqlite3").exists()
        return
    if outcome in {"unknown", "deepseek_wrong_model"}:
        with pytest.raises(ai_provider.ProviderError, match="reconcile it before retrying"):
            generate()
    assert len(calls) == 1
    with sqlite3.connect(budget.with_suffix(".usage.sqlite3")) as db:
        expected = "not_sent" if outcome == "not_admitted" else (
            "unknown" if outcome in {"unknown", "deepseek_wrong_model"} else "settled")
        assert db.execute("SELECT state FROM requests").fetchall() == [(expected,)]
