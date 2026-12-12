import asyncio
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
from services import ai_provider


def mock_portal(monkeypatch, suggestion):
    calls = []

    class Provider:
        async def generate(self, prompt, *, feature):
            calls.append((feature, prompt))
            return suggestion

    monkeypatch.setattr(ai_provider, "get_provider", Provider)
    return calls


@pytest.mark.parametrize("mark", [" ", "x"])
def test_polish_uses_portal_and_preserves_checklist_state(monkeypatch, mark):
    calls = mock_portal(monkeypatch, f"- [{mark}] i may finish this tomorrow.")
    result = asyncio.run(
        main.polish_journal_entry(
            main.JournalEntryPolishRequest(
                entry=f"- [{mark}] I might finish this tomorrow.", section="domestic"
            )
        )
    )

    assert result["suggestion"] == f"- [{mark}] 🏠 I may finish this tomorrow"
    (feature, prompt), = calls
    assert feature == "polish"
    assert f"- [{mark}] I might finish this tomorrow." in prompt
    assert "Correct obvious spelling mistakes" in prompt
    assert "Section: The Domestic Breach" in prompt


def test_polish_rejects_suggestions_that_change_checklist_state(monkeypatch):
    mock_portal(monkeypatch, "- [x] Completed it.")

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            main.polish_journal_entry(
                main.JournalEntryPolishRequest(entry="- [ ] It is still pending.")
            )
        )

    assert error.value.status_code == 503
    assert "checklist formatting" in error.value.detail


def test_polish_rejects_conversational_fallback_without_replacing_draft(monkeypatch):
    mock_portal(monkeypatch, "I'm sorry, but I don't understand your response. Please rephrase your message.")

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            main.polish_journal_entry(
            main.JournalEntryPolishRequest(entry="I had a difficult day at work.")
            )
        )

    assert error.value.status_code == 503
    assert "conversational reply" in error.value.detail
    assert "not been changed" in error.value.detail


def test_polish_formats_capitalization_period_and_section_emoji():
    result = main.format_polished_journal_entry(
        " okay this is another test of the system. ",
        "okay this is another test of the system",
        "sanctum",
    )

    assert result == "🧪 Okay this is another test of the system"

    checklist_result = main.format_polished_journal_entry(
        "- [ ] i will test this.", "- [ ] i will test this.", "sanctum"
    )
    assert checklist_result == "- [ ] 🧪 I will test this"


def test_polish_rejects_empty_draft_without_calling_portal():
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.polish_journal_entry(main.JournalEntryPolishRequest(entry="  ")))

    assert error.value.status_code == 422
