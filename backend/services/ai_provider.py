"""Navis-Protocol inference policy. Forge uses the dedicated Portal adapter."""
from typing import Protocol

MODEL = "moonshotai/kimi-k3.1-pro-20261023"
ENDPOINT = "wafer/us"
FEATURES = ("banter", "brief", "forge", "holocron", "neural_chat", "polish", "reid", "warroom")


class ProviderError(RuntimeError):
    """A safe diagnostic for inference denied by application policy."""


class TextProvider(Protocol):
    async def generate(
        self, prompt: str, *, system: str | None = None, feature: str = "general", **kwargs: object
    ) -> str: ...


def blocker(feature, *, background=False):
    if feature == "forge":
        return "Forge requires the Portal preview route with explicit external-text consent."
    if background:
        return "Portal background banter has no approved Navis-Protocol grant."
    if feature in FEATURES:
        return f"Portal has no approved Navis-Protocol grant for {feature}."
    return "Portal generation requires a registered Navis-Protocol workflow."


def diagnostics():
    return {
        "provider": "portal",
        "model": MODEL,
        "endpoint": ENDPOINT,
        "background_enabled": False,
        "configured_features": [],
        "enabled": False,
        "blockers": {feature: blocker(feature) for feature in FEATURES},
    }


class PortalOnlyProvider:
    async def generate(self, prompt, *, system=None, feature="general", background=False):
        if feature not in FEATURES or feature == "forge" or (background and feature != "banter"):
            raise ProviderError(blocker(feature, background=background))
        from services import portal_bootstrap
        return await portal_bootstrap.generate_text(feature, prompt, system, background=background)


def get_provider() -> TextProvider:
    return PortalOnlyProvider()
