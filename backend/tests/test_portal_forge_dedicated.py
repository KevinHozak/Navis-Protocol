"""Disposable Windows loopback qualification for the dedicated Forge route."""
import asyncio
from contextlib import nullcontext
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(os.name != "nt", reason="Portal package validation requires Windows")
def test_forge_only_parasail_gateway(tmp_path):
    portal = Path(os.environ.get("NAVIS_PORTAL_SOURCE", Path(__file__).parents[3] / "Navis-Portal"))
    if not (portal / "portal_gateway" / "protocol_client.py").is_file():
        pytest.skip("Companion Portal source is unavailable")
    probe = subprocess.run(
        [sys.executable, "-B", str(Path(__file__).with_name("test_portal_forge_dedicated.py")),
         str(tmp_path), str(portal)],
        capture_output=True, text=True, timeout=75,
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr


def qualify(work, portal):
    import socket
    import threading
    import time
    from unittest.mock import patch

    sys.path[:0] = [str(portal), str(portal / "tests"), str(Path(__file__).parents[1])]
    from portal_gateway import service
    from portal_gateway.service_package import build
    from test_gateway import config

    root = service.private_directory(work / "NavisProtocol-Forge-Portal")
    state, releases = root / "portal-state", root / "portal-releases"
    service.initialize(state, releases)
    archive = work / "portal.zip"
    release_id = service.install(archive, build(portal, archive), state, releases)
    release = releases / release_id
    profiles = service.private_directory(root / "profiles")
    accounting = service.private_directory(root / "accounting")
    vault = work / "empty-vault"
    (vault / "Companions").mkdir(parents=True)
    raw = config(state / "ledger.sqlite3", calls=100)
    now = int(time.time() * 1000)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        raw["listen"]["port"] = listener.getsockname()[1]
    raw["limits"].update(max_output_tokens_per_call=2048, global_lifetime_max_tokens=1_500_000,
                         global_lifetime_budget_usd_micros=3_000_000)
    route = raw["routes"][0]
    route.update(token_profile="deepseek-v41-parasail-fp8-text-v1", max_output_tokens=2048)
    route["evidence"].update(observed_at_ms=now-1000, expires_at_ms=now+60_000)
    app = "navis-protocol-forge"
    raw["apps"][0].update(id=app, data_class="private_text", lifetime_budget_usd_micros=3_000_000,
                          lifetime_max_tokens=1_500_000)
    service.atomic(state / "config.json", raw)

    # Import only the compiled manifest's package for the running test.
    for name in list(sys.modules):
        if name.startswith(("portal_gateway", "portal_client")):
            del sys.modules[name]
    sys.path.insert(0, str(release))
    from portal_gateway import background_host, host_native, host_profile, protocol_client, service
    from portal_gateway.commitment import commitment
    from portal_gateway.deepseek_profile import prompt_bound
    from portal_gateway.gateway import Gateway
    from portal_gateway.server import GatewayHTTPServer, make_handler
    from portal_gateway.service_identity import description
    from portal_gateway.store import BudgetStore
    from services import portal_bootstrap, portal_forge

    os.environ["PORTAL_TEST_UPSTREAM_KEY"] = "synthetic-upstream"
    os.environ["PORTAL_TEST_APP_KEY"] = "synthetic-forge-app-key-01234567890123456789"
    cfg = service.config(state)
    model, endpoint = portal_bootstrap.DEEPSEEK_ROUTE
    key = os.environ["PORTAL_TEST_APP_KEY"]
    target = "Navis-Portal/Protocol/navis-protocol-forge/fixture"
    sent, key_reads = [], []

    def fake_upstream(payload, upstream_key, _timeout):
        assert upstream_key == "synthetic-upstream"
        sent.append(payload)
        fields = ("name", "role", "gender", "height", "home_realm", "voice_id", "personality",
                  "atmosphere", "description")
        blueprint = dict.fromkeys(fields, "Generated fixture")
        blueprint.update(name="Aster", voice_id="en-US-JennyNeural")
        prompt = prompt_bound(payload["messages"])
        return json.dumps({
            "model": model, "choices": [{"index": 0, "finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps(blueprint)}}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": 120,
                      "total_tokens": prompt + 120, "cost": "0.000001"},
        }).encode()

    gateway = Gateway(cfg, {app: key}, "synthetic-upstream", transport=fake_upstream, clock_ms=lambda: now)
    gateway.service_identity = description("1" * 32, cfg.listen_port)
    gateway.service_secret = "2" * 64
    service.atomic(state / "instance.json", {"service": gateway.service_identity, "secret": gateway.service_secret})
    server = GatewayHTTPServer(("127.0.0.1", cfg.listen_port), make_handler(gateway), settings=cfg.http)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    generation = "3" * 32
    profile_path = profiles / "forge.json"
    profile = {
        "schema_version": 2, "feature": "forge", "host_mode": "protocol-forge",
        "portal_release_root": str(release), "portal_release_id": release_id, "portal_state": str(state),
        "app_key_target": target, "alias": "deepseek-small", "canonical_model_id": model, "endpoint_tag": endpoint,
        "commitment": commitment(cfg, app, "deepseek-small")[1],
        "feature_ledger": str(accounting / "portal-forge.sqlite3"),
        "feature_caps": {"usd_micros": 3_000_000, "calls": 100, "tokens": 1_500_000},
        "max_input_bytes": 12_000, "max_input_tokens": 16_384, "max_tokens": 2048,
        "timeout_seconds": 2, "call_ceiling_micros": 75_000,
    }
    service.atomic(profile_path, profile)
    request = {"entity_type": "companion", "name": "Aster", "prompt": "Synthetic preview",
               "provider": "portal", "portal_opt_in": True, "allow_external_text": True, "operation_id": "forge-test"}

    def review(*, _root):
        assert _root == root
        return nullcontext({"state": str(state), "release": str(release), "release_id": release_id})

    def status(*, _root, **_kwargs):
        assert _root == root
        return {"state": "running", "generation": generation, "release_id": release_id,
                "service": gateway.service_identity}

    def read_key(_broker, selected):
        key_reads.append(selected)
        assert selected == target
        return key.encode()

    def call(*, expected_host_generation=None, **changes):
        return asyncio.run(portal_forge.submit(
            vault, {**request, **changes}, expected_host_generation=expected_host_generation
        ))

    owner = host_native.process_identity()
    try:
        with (
            patch.dict(os.environ, {"NAVIS_PORTAL_ENABLED": "1", "NAVIS_FORGE_PORTAL_PROFILE": str(profile_path)}),
            patch("services.online_ai._read_config", return_value={"enabled": True, "allow_vault_content": True}),
            patch.object(host_native, "canonical_root", return_value=work / "Navis-Portal"),
            patch.object(host_profile, "reviewed", side_effect=review),
            patch.object(background_host, "status", side_effect=status),
            patch.object(background_host, "_record", return_value={"generation": generation, "host": owner}),
            patch.object(protocol_client.WindowsCredentialBroker, "read", read_key),
        ):
            with pytest.raises(portal_forge.PortalFeatureError, match="PORTAL_PRIVACY_OPT_IN_REQUIRED"):
                call(allow_external_text=False)
            service.atomic(profile_path, {
                **profile, "app_key_target": "Navis-Portal/Protocol/navis-protocol-other/fixture",
            })
            for expected_generation in (None, generation):
                with pytest.raises(portal_forge.PortalFeatureError, match="PORTAL_UNAVAILABLE_OR_INVALID_PROFILE") as denied:
                    call(expected_host_generation=expected_generation)
                assert denied.value.receipt["billing_state"] == "not_sent"
                assert denied.value.receipt["cost_usd"] is None
            assert not sent and not key_reads
            assert gateway.store.snapshot()["calls"] == []
            assert not Path(profile["feature_ledger"]).exists()
            service.atomic(profile_path, {**profile, "endpoint_tag": "parasail/other"})
            with pytest.raises(portal_forge.PortalFeatureError, match="PORTAL_DEEPSEEK_ROUTE_UNAPPROVED"):
                call()
            assert not sent and not key_reads
            service.atomic(profile_path, {**profile, "call_ceiling_micros": 1})
            denied = portal_bootstrap.invoke(profile_path, "Synthetic budget test", "", "over-budget",
                                             threading.Event(), vault, generation, require_dedicated=True)
            assert "CEILING" in denied["receipt"]["code"], denied
            assert not sent
            service.atomic(profile_path, profile)
            result = call()
            assert result["portal_receipt"]["billing_state"] == "settled"
            assert result["blueprint"]["name"] == "Aster"
            assert len(sent) == 1 and sent[0]["provider"]["only"] == [endpoint]
            with pytest.raises(portal_forge.PortalFeatureError, match="PORTAL_DUPLICATE_OPERATION"):
                call()
            assert len(sent) == 1
            assert len([r for r in gateway.store.snapshot()["calls"] if r["status"] == "settled"]) == 1
            book = BudgetStore(Path(profile["feature_ledger"]))
            try:
                entries = book.snapshot()["calls"]
                assert len(entries) == 2
                assert sorted(row["actual_usd"] for row in entries) == [0, 1]
            finally:
                book.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        gateway.store.close()


if __name__ == "__main__":
    qualify(Path(sys.argv[1]), Path(sys.argv[2]))
