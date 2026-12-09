"""Shared test helpers. These are unit-test fixtures only; the product never uses made-up events."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from recess.config import Settings
from recess.models import Event, ParsedRequest, Preferences, RankedPick, RerankResult
from recess.service import Recess
from recess.store import Store

TZ = "America/Chicago"
NOW = datetime(2026, 12, 10, 9, 0, tzinfo=ZoneInfo(TZ))  # a Thursday


class FakeLLM:
    """Deterministic stand-in for Claude: records calls, returns canned answers."""

    def __init__(self, parsed: ParsedRequest | None = None, web: list[Event] | None = None):
        self.parsed = parsed
        self.web = web or []
        self.calls: list[str] = []

    def triage(self, emails, prefs):
        self.calls.append("triage")
        return {e["id"] for e in emails if "event" in e["subject"].lower()}

    def extract(self, text, context, prefs):
        self.calls.append("extract")
        return [Event(title=line.split("|")[0].strip(), start_date=line.split("|")[1].strip())
                for line in text.splitlines() if line.count("|") == 1]

    def parse_request(self, request, now, prefs):
        self.calls.append("parse")
        return self.parsed

    def rerank(self, request, prefs, free_time, candidates, k):
        self.calls.append("rerank")
        return RerankResult(picks=[RankedPick(id=c.id, reason="fits") for c in reversed(candidates)][:k])

    def web_events(self, request, parsed, prefs):
        self.calls.append("web")
        return self.web


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "test.db")
    s.set_preferences("u1", Preferences(city="Chicago", region="IL", country="US", timezone=TZ,
                                        interests=["Outdoors & hiking"], deal_types=["Food & drink deals"],
                                        quiz_completed_at="2026-12-01T00:00:00+00:00"))
    yield s
    s.close()


@pytest.fixture
def settings(tmp_path):
    return Settings(home=tmp_path, model="test-model", user_id="u1")


def make_recess(store, settings, llm, now=NOW):
    app = Recess(settings, store, llm, "u1", google={}, surface="test")
    app.now = lambda: now  # freeze time
    return app
