from datetime import datetime

import pytest

from scripts import sync_watch_history


@pytest.mark.parametrize("today, expected_end", [
    (datetime(2026, 11, 30), datetime(2026, 12, 1)),
    (datetime(2026, 12, 31), datetime(2027, 1, 1)),
    (datetime(2028, 2, 29), datetime(2028, 3, 1)),
])
def test_watch_history_includes_last_day_of_month(monkeypatch, today, expected_end):
    class Clock(datetime):
        @classmethod
        def now(cls):
            return today

    observed = []
    monkeypatch.setattr(sync_watch_history, "datetime", Clock)
    monkeypatch.setattr(sync_watch_history, "_load_last_sync_date", lambda: today.date())
    monkeypatch.setattr(sync_watch_history, "fetch_watch_history", lambda start, end: observed.append((start, end)) or {})
    monkeypatch.setattr(sync_watch_history, "_save_last_sync_date", lambda date: None)

    sync_watch_history.sync_watch_history()

    assert observed == [(today, expected_end)]
