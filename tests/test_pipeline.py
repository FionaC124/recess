from datetime import datetime

from conftest import NOW, FakeLLM, make_recess
from recess.google_calendar import Busy, FixedCalendar
from recess.models import Event, ParsedRequest
from recess.search.pipeline import PipelineConfig


def seed(store):
    store.upsert_event("u1", Event(title="Morning bird walk", start_date="2026-12-12", start_time="10:30",
                                   is_free=True, categories=["outdoors"]), "email", "parks@city.org")
    store.upsert_event("u1", Event(title="Afternoon garden tour", start_date="2026-12-12", start_time="14:00",
                                   price_min=10, categories=["outdoors"]), "email", "garden@news.com")


def test_busy_morning_removes_clashing_event_and_keeps_afternoon(store, settings):
    seed(store)
    parsed = ParsedRequest(date_from="2026-12-12", date_to="2026-12-12", keywords=["outdoor", "walk", "garden"])
    llm = FakeLLM(parsed=parsed)
    app = make_recess(store, settings, llm)
    cal = FixedCalendar([Busy(NOW.replace(day=12, hour=10), NOW.replace(day=12, hour=12), "Brunch")])
    out = app.find("something outdoorsy Saturday", calendar=cal, config=PipelineConfig(web=False))
    assert [r["title"] for r in out["results"]] == ["Afternoon garden tour"]
    assert out["results"][0]["fits_calendar"] is True
    assert out["skipped_because_busy"] == [{"title": "Morning bird walk", "busy_with": "Brunch"}]
    assert any("12:30pm" in f for f in out["free_time"])
    assert llm.calls == ["parse", "rerank"]


def test_web_results_join_and_are_saved_to_index(store, settings):
    seed(store)
    parsed = ParsedRequest(date_from="2026-12-12", date_to="2026-12-12", keywords=["skating"])
    web = [Event(title="Ice skating ribbon", start_date="2026-12-12", start_time="16:00", url="https://www.parks.example/skate")]
    llm = FakeLLM(parsed=parsed, web=web)
    app = make_recess(store, settings, llm)
    out = app.find("ice skating", calendar=FixedCalendar([]))
    assert "Ice skating ribbon" in [r["title"] for r in out["results"]]
    assert out["sources"]["web"] == 1
    # same request again: served from the web cache, no second web search
    app.find("ice skating", calendar=FixedCalendar([]))
    assert llm.calls.count("web") == 1


def test_baseline_needs_no_llm(store, settings):
    seed(store)
    llm = FakeLLM()
    app = make_recess(store, settings, llm, now=datetime(2026, 12, 11, 9, tzinfo=NOW.tzinfo))
    out = app.find("garden tour", calendar=None,
                   config=PipelineConfig(parse=False, calendar=False, web=False, rerank=False))
    assert out["results"][0]["title"] == "Afternoon garden tour"
    assert out["results"][0]["fits_calendar"] is None  # calendar not checked
    assert llm.calls == []


def test_missing_city_asks_for_setup(store, settings):
    from recess.models import Preferences
    store.set_preferences("u1", Preferences())
    out = make_recess(store, settings, FakeLLM()).find("anything", calendar=FixedCalendar([]))
    assert "city" in out["error"]


def test_usage_is_logged(store, settings):
    seed(store)
    app = make_recess(store, settings, FakeLLM(parsed=ParsedRequest(date_from="2026-12-12", date_to="2026-12-12")))
    app.find("anything", calendar=FixedCalendar([]), config=PipelineConfig(web=False))
    assert {"user_id": "u1", "surface": "test", "action": "find", "n": 1} in store.usage_summary("u1")
