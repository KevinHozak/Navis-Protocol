"""The shared provider cannot bypass Portal or Forge request consent."""
import asyncio

import pytest

from services import ai_provider, forge_service


@pytest.mark.parametrize("legacy_provider", ["ollama", "openrouter", "gemini"])
def test_legacy_selection_cannot_enable_generation(legacy_provider, monkeypatch):
    monkeypatch.setenv("NAVIS_AI_PROVIDER", legacy_provider)
    monkeypatch.setenv("NAVIS_PORTAL_ENABLED", "0")
    monkeypatch.delenv("NAVIS_NEURAL_CHAT_PORTAL_PROFILE", raising=False)
    with pytest.raises(ai_provider.ProviderError, match="Portal has no approved"):
        asyncio.run(ai_provider.get_provider().generate("Synthetic request", feature="neural_chat"))


def test_forge_default_route_requires_explicit_portal_consent(tmp_path):
    with pytest.raises(ai_provider.ProviderError, match="explicit external-text consent"):
        asyncio.run(forge_service.submit(tmp_path, {"entity_type": "companion", "name": "Fixture", "prompt": "Synthetic"}))
    assert not list(tmp_path.iterdir())
