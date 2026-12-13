"""Load the verified Portal package and dispatch approved Protocol text workflows."""
import asyncio
from decimal import Decimal
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import sys
import threading
from services import openrouter_provider as accounting
from services.ai_provider import ENDPOINT, MODEL, ProviderError, blocker
from services.portal_private_files import verify_private_path

NEURAL_CHAT_APP = "navis-protocol-neural-chat"
DEEPSEEK_ROUTE = ("deepseek/deepseek-v4.1-flash-20260910", "parasail/fp8")
FORGE_APP = "navis-protocol-forge"
FORGE_HOST_MODE = "protocol-forge"


class ForgeCredentialScopeError(ValueError):
    """The dedicated Forge profile selected a credential outside its scope."""


# Separate roots keep releases, credentials, policies and ledgers isolated.
DEDICATED_TEXT_ROOTS = {
    "banter": "NavisProtocol-Banter-Portal",
    "brief": "NavisProtocol-Brief-Portal",
    "holocron": "NavisProtocol-Holocron-Portal",
    "neural_chat": "NavisProtocol-Portal",
    "polish": "NavisProtocol-Polish-Portal",
    "warroom": "NavisProtocol-WarRoom-Portal",
    "reid": "NavisProtocol-Reid-Portal",
}


def _dedicated_profile_selection(feature, background):
    if background or feature not in DEDICATED_TEXT_ROOTS:
        return None
    return os.environ.get(f"NAVIS_{feature.upper()}_PORTAL_PROFILE")


def read_profile(path):
    with Path(path).open("rb") as source:
        raw=source.read(65537)
    if len(raw)>65536:raise ValueError()
    def unique(pairs):
        out={}
        for key,value in pairs:
            if key in out:raise ValueError()
            out[key]=value
        return out
    return json.loads(raw,object_pairs_hook=unique,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))


def _load_adapter(profile_path):
    verify_private_path(Path(profile_path).parent)
    verify_private_path(profile_path)
    profile=read_profile(profile_path)
    root=Path(profile["portal_release_root"])
    expected=profile["portal_release_id"]
    if not root.is_absolute() or not re.fullmatch(r"[0-9a-f]{64}",expected):raise ValueError()
    verify_private_path(root)
    verify_private_path(root/"manifest.json")
    manifest=read_profile(root/"manifest.json")
    if hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()).hexdigest()!=expected:raise ValueError()
    entries=manifest["files"]
    if not isinstance(entries,dict) or not 1<=len(entries)<=64:raise ValueError()
    total=0
    for name,sha in entries.items():
        if not re.fullmatch(r"(?:(?:portal_gateway|portal_client)/[a-z_]+\.py|qualification/deepseek-v41/[A-Za-z_.]+|bootstrap\.py)",name):raise ValueError()
        target=root/name
        verify_private_path(target)
        for parent in target.parents:
            if parent==root:break
            verify_private_path(parent)
        total+=target.stat().st_size
        if total>16*1024*1024:raise ValueError()
        if hashlib.sha256(target.read_bytes()).hexdigest()!=sha:raise ValueError()
    for name,module in list(sys.modules.items()):
        if name in {"portal_gateway","portal_client"} or name.startswith(("portal_gateway.","portal_client.")):
            path=getattr(module,"__file__",None)
            if path is None or not Path(path).resolve().is_relative_to(root.resolve()):raise ValueError()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    adapter=importlib.import_module("portal_gateway.protocol_client")
    return profile,root,adapter


def status_generation(profile_path, *, require_dedicated=False):
    """Status-only attach to the selected Forge host."""
    profile,root,_=_load_adapter(profile_path)
    if require_dedicated and profile.get("host_mode") != FORGE_HOST_MODE:
        raise ValueError("Dedicated Forge Portal profile required.")
    if profile.get("schema_version")==1:return None
    if profile.get("schema_version")!=2 or profile.get("host_mode") not in {"shared", FORGE_HOST_MODE}:raise ValueError()
    if Path(profile["portal_release_root"]).resolve()!=root.resolve():raise ValueError()
    host_args = forge_host_args(profile, profile_path)
    host_profile=importlib.import_module("portal_gateway.host_profile")
    background_host=importlib.import_module("portal_gateway.background_host")
    with host_profile.reviewed(**host_args) as host_doc:
        if (Path(host_doc["state"]).resolve()!=Path(profile["portal_state"]).resolve()
                or Path(host_doc["release"]).resolve()!=root.resolve()
                or host_doc["release_id"]!=profile["portal_release_id"]):raise ValueError()
    status=background_host.status(timeout_ms=3000, **host_args)
    generation=status.get("generation") if status.get("state")=="running" else None
    if (status.get("release_id")!=profile["portal_release_id"] or not isinstance(generation,str)
            or not re.fullmatch(r"[0-9a-f]{32}",generation)):
        raise ValueError()
    return generation


def forge_host_args(profile, profile_path):
    if profile.get("host_mode") != FORGE_HOST_MODE:
        return {}
    target = profile.get("app_key_target")
    if not isinstance(target, str) or not re.fullmatch(r"Navis-Portal/Protocol/navis-protocol-forge/[A-Za-z0-9_.-]+", target):
        raise ForgeCredentialScopeError()
    native = importlib.import_module("portal_gateway.host_native")
    root = native.canonical_root().parent / "NavisProtocol-Forge-Portal"
    verify_private_path(root)
    if (
        profile.get("schema_version") != 2
        or profile.get("feature") != "forge"
        or Path(profile_path).resolve() != (root / "profiles" / "forge.json").resolve()
        or Path(profile["portal_state"]).resolve() != (root / "portal-state").resolve()
        or Path(profile["portal_release_root"]).resolve() != (root / "portal-releases" / profile["portal_release_id"]).resolve()
        or Path(profile["feature_ledger"]).resolve() != (root / "accounting" / "portal-forge.sqlite3").resolve()
    ):
        raise ValueError("Invalid dedicated Forge Portal binding.")
    return {"_root": root}


def route_blocker(profile, app_id, *, data_class="private_text"):
    """Validate the selected workflow route without selecting an alternate."""
    selected = profile.get("canonical_model_id"), profile.get("endpoint_tag")
    workflow = app_id.removeprefix("navis-protocol-")
    dedicated_deepseek = workflow in {"banter", "brief", "forge", "holocron", "polish", "warroom", "reid"} and profile.get("host_mode") == f"protocol-{workflow}"
    if dedicated_deepseek:
        allowed = (DEEPSEEK_ROUTE,)
        pin_error = "PORTAL_DEEPSEEK_ROUTE_UNAPPROVED"
    elif app_id == NEURAL_CHAT_APP:
        allowed = ((MODEL, ENDPOINT), DEEPSEEK_ROUTE)
        pin_error = "PORTAL_NEURAL_CHAT_ROUTE_UNAPPROVED"
    else:
        allowed = ((MODEL, ENDPOINT),)
        pin_error = "PORTAL_KIMI_ROUTE_REQUIRED"
    if selected not in allowed:
        return pin_error
    service = importlib.import_module("portal_gateway.service")
    read_commitment = importlib.import_module("portal_gateway.commitment").commitment
    config = service.config(profile["portal_state"])
    if app_id == FORGE_APP and dedicated_deepseek and (
        set(config.apps) != {FORGE_APP}
        or len(config.routes) != 1
        or not Path(config.database_path).resolve().is_relative_to(Path(profile["portal_state"]).resolve())
    ):
        return "PORTAL_FORGE_POLICY_UNAPPROVED"
    try:
        policy, digest = read_commitment(config, app_id, profile["alias"])
    except KeyError:
        return "PORTAL_PROTOCOL_FORGE_GRANT_REQUIRED"
    if (policy.get("canonical_model_id"), policy.get("endpoint_tag"), policy.get("privacy_class")) != (
        *selected, "deny_zdr"
    ):
        return pin_error
    if policy.get("data_class") != data_class or policy.get("pre_dispatch_alternate") is not None:
        return "PORTAL_FORGE_POLICY_UNAPPROVED"
    if (app_id != FORGE_APP or dedicated_deepseek) and policy.get("workflow_id") != app_id:
        return "PORTAL_WORKFLOW_BINDING_REQUIRED"
    if digest != profile.get("commitment"):
        return "PORTAL_FORGE_COMMITMENT_CHANGED"
    return None


def forge_route_blocker(profile):
    return route_blocker(profile, FORGE_APP)


def invoke(profile_path,prompt,system,operation_id,cancel,vault_root,expected_host_generation=None,*,require_dedicated=False):
    profile,_,adapter=_load_adapter(profile_path)
    if require_dedicated and profile.get("host_mode") != FORGE_HOST_MODE:
        return {"complete":False,"receipt":{"provider":"portal","feature":"forge","code":"PORTAL_PROFILE_INVALID","billing_state":"not_sent","cost_usd":None}}
    if profile.get("schema_version")==2 and expected_host_generation is None:
        return {"complete":False,"receipt":{"provider":"portal","feature":"forge","code":"PORTAL_HOST_MANUAL_START_REQUIRED","billing_state":"not_sent","cost_usd":None}}
    if code := forge_route_blocker(profile):
        return {"complete": False, "receipt": {
            "provider": "portal", "feature": "forge", "code": code,
            "billing_state": "not_sent", "cost_usd": None,
        }}
    host_args = forge_host_args(profile, profile_path)
    return adapter.generate(profile,prompt,system,operation_id,cancel,profile_path=profile_path,vault_root=vault_root,
                            shared_host=expected_host_generation is not None,
                            expected_host_generation=expected_host_generation,
                            **({"host_root": host_args["_root"]} if host_args else {}))


def profile_path(feature, *, background=False):
    if background and feature == "banter" and _dedicated_profile_selection(feature, False):
        return None
    if configured := _dedicated_profile_selection(feature, background):
        path = Path(configured)
        if not path.is_absolute() or path.name != f"{feature}.json":
            raise ProviderError(f"The separate {feature} Portal profile path is invalid.")
        return path
    root = os.environ.get("NAVIS_PORTAL_TEXT_PROFILES")
    if not root or os.environ.get("NAVIS_PORTAL_ENABLED") != "1":
        return None
    path = Path(root)
    name = f"{feature}-background" if background else feature
    return path / f"{name}.json" if path.is_absolute() else None


async def generate_text(feature, prompt, system, *, background=False):
    path = profile_path(feature, background=background)
    if path is None:
        raise ProviderError(blocker(feature, background=background))
    cancel = threading.Event()
    try:
        return await asyncio.to_thread(_generate, path, feature, prompt, system or "", background, cancel)
    except asyncio.CancelledError:
        cancel.set()
        raise
    except (ProviderError, accounting.OpenRouterError) as error:
        raise ProviderError(str(error)) from None
    except Exception:
        raise ProviderError(f"Portal {feature} is unavailable or its approved profile is invalid.") from None


def _generate(path, feature, prompt, system, background, cancel):
    profile, release, _ = _load_adapter(path)
    scoped_feature = f"{feature}-background" if background else feature
    slug = scoped_feature.replace("_", "-")
    app_id = f"navis-protocol-{slug}"
    separate = bool(_dedicated_profile_selection(feature, background))
    host_mode = f"protocol-{slug}" if separate else "shared"
    if (
        profile.get("schema_version") != 2
        or profile.get("host_mode") != host_mode
        or path.stem != scoped_feature
        or profile.get("feature") != scoped_feature
        or not re.fullmatch(rf"Navis-Portal/Protocol/{app_id}/[A-Za-z0-9_.-]+", profile.get("app_key_target", ""))
    ):
        raise ProviderError("Portal requires a scoped Navis-Protocol workflow profile.")
    native = importlib.import_module("portal_gateway.host_native")
    host_args = {}
    budget_path = None
    if separate:
        host_root = native.canonical_root().parent / DEDICATED_TEXT_ROOTS[feature]
        if (
            path.resolve() != (host_root / "profiles" / f"{feature}.json").resolve()
            or Path(profile["portal_state"]).resolve() != (host_root / "portal-state").resolve()
            or release.resolve().parent != (host_root / "portal-releases").resolve()
            or (profile["canonical_model_id"], profile["endpoint_tag"]) != DEEPSEEK_ROUTE
        ):
            raise ProviderError(f"The profile does not bind the dedicated {feature} Portal registration.")
        verify_private_path(host_root)
        host_args = {"_root": host_root}
        budget_path = host_root / "profiles" / f"{slug}-budget.json"
        verify_private_path(budget_path)
    if code := route_blocker(profile, app_id):
        raise ProviderError(f"{blocker(feature, background=background)} ({code})")

    # Preserve per-feature approval, input/output bounds and the existing ledger,
    # including any unresolved reservations from the former direct route.
    policy_path, policy = accounting._config(budget_path) if separate else accounting._config()
    verify_private_path(policy_path.parent)
    verify_private_path(policy_path)
    limits = accounting._route(policy, feature, background)
    if (limits["model"], limits["provider"]) != (profile["canonical_model_id"], profile["endpoint_tag"]):
        raise ProviderError("The workflow budget requires a fresh review for the selected Portal route.")
    if not isinstance(prompt, str) or not prompt.strip() or not isinstance(system, str):
        raise ProviderError("Portal text input is invalid.")
    size = len((prompt + system).encode("utf-8"))
    if size > limits["max_input_chars"]:
        limit = limits["max_input_chars"]
        if feature == "brief":
            raise ProviderError(
                f"The numbered note and brief instructions exceed the {limit:,}-byte limit for Actionable Brief. "
                "Shorten the note and try again."
            )
        if feature == "polish":
            raise ProviderError(
                f"The draft and editing instructions exceed the {limit:,}-byte limit for journal polish. "
                "Shorten the draft and try again."
            )
        raise ProviderError("Portal text exceeds the approved workflow input limit.")

    host_profile = importlib.import_module("portal_gateway.host_profile")
    host = importlib.import_module("portal_gateway.background_host")
    service = importlib.import_module("portal_gateway.service")
    credentials = importlib.import_module("portal_gateway.credentials")
    sdk = importlib.import_module("portal_client")
    with host_profile.reviewed(**host_args) as host_doc:
        if (
            Path(host_doc["state"]).resolve() != Path(profile["portal_state"]).resolve()
            or Path(host_doc["release"]).resolve() != release.resolve()
            or host_doc["release_id"] != profile["portal_release_id"]
        ):
            raise ProviderError("Portal workflow profile does not match the registered shared host.")
        status = host.status(timeout_ms=3000, cancel=cancel, **host_args)
        if (
            status.get("state") != "running" or status.get("release_id") != profile["portal_release_id"]
            or not re.fullmatch(r"[0-9a-f]{32}", status.get("generation") or "")
        ):
            raise ProviderError("Portal shared host is unavailable.")
        record = host._record(host_profile.paths(**host_args), host_doc)
        owner = record.get("host")
        if not isinstance(owner, dict) or record.get("generation") != status.get("generation"):
            raise ProviderError("Portal shared host identity changed.")
        with native.process_handle(owner):
            observation = service.discover(profile["portal_state"], client=True, owner_identity=owner)
            if not observation["readiness"]["ready"] or observation["service"] != status.get("service"):
                raise ProviderError("Portal shared host is not ready.")
            key = credentials.WindowsCredentialBroker().read(profile["app_key_target"])
            if key is None:
                raise ProviderError("Portal workflow credential is unavailable.")
            port = observation["service"]["port"]
            def verify_peer(sock):
                native.verify_listener(port, owner, peer_port=sock.getsockname()[1])
            client = sdk.PortalClient(port, key.decode("utf-8"), peer_verifier=verify_peer)
            if cancel.is_set():
                raise ProviderError("Portal request was canceled before dispatch.")
            return _complete(client, sdk, profile, policy_path, policy, limits, feature, prompt, system, size, cancel)


def _complete(client, sdk, profile, path, policy, limits, feature, prompt, system, size, cancel):
    request_id, reserved = accounting._reserve(path, policy, limits, feature, size)
    try:
        result = client.complete(
            sdk.Operation(request_id), prompt, system=system or None, alias=profile["alias"],
            max_tokens=limits["max_output_tokens"], deadline_seconds=limits["timeout_seconds"],
            cancel=cancel, commitment=profile["commitment"],
            ceiling_usd_micros=int(Decimal(str(reserved)) * 1_000_000),
            ceiling_tokens=size * 4 + 256 + limits["max_output_tokens"],
        )
        cost = Decimal(result.cost_usd)
        if not cost.is_finite() or cost < 0 or cost > Decimal(str(reserved)) or result.model != profile["canonical_model_id"]:
            raise ProviderError("Portal returned an invalid settlement. Reconcile the held reservation.")
        accounting._finish(path, request_id, cost=float(cost), state="settled")
    except sdk.ClientError as error:
        if error.kind in {"not_sent", "not_admitted"}:
            accounting._finish(path, request_id, cost=0, state="not_sent")
        else:
            accounting._finish(path, request_id)
        raise ProviderError(f"Portal rejected or could not settle the request ({error.code}).") from None
    except BaseException:
        accounting._finish(path, request_id)
        raise
    if result.finish_reason != "stop" or not result.text.strip():
        raise ProviderError("Portal returned incomplete text.")
    return result.text.strip()
