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


def test_new_user_gets_the_quiz_before_any_recommendations(store, settings):
    from recess.models import Preferences
    store.set_preferences("u1", Preferences())
    llm = FakeLLM()
    out = make_recess(store, settings, llm).find("anything", calendar=FixedCalendar([]))
    assert out["needs_quiz"] is True
    assert {q["id"] for q in out["questions"]} >= {"city", "interests", "budget", "deal_types"}
    assert llm.calls == []  # no Claude spend before the quiz


def test_deal_with_no_fixed_time_survives_a_busy_calendar_and_kind_filter_works(store, settings):
    deal = Event(kind="deal", title="BOGO burritos", brand="Chipotle", start_date="2026-12-11",
                 end_date="2026-12-13", venue="Any Chipotle location", categories=["food"])
    store.upsert_event("u1", deal, "email", "chipotle@email.com")
    seed(store)
    parsed = ParsedRequest(date_from="2026-12-12", date_to="2026-12-12", kinds=["deal"])
    app = make_recess(store, settings, FakeLLM(parsed=parsed))
    cal = FixedCalendar([Busy(NOW.replace(day=12, hour=9), NOW.replace(day=12, hour=22), "All-day thing")])
    out = app.find("any food deals saturday", calendar=cal, config=PipelineConfig(web=False))
    assert [(r["title"], r["kind"], r["brand"]) for r in out["results"]] == [("BOGO burritos", "deal", "Chipotle")]
    assert out["results"][0]["fits_calendar"] is None  # flexible timing: rerank suggests when to go


def test_open_request_uses_quiz_interests_to_retrieve(store, settings):
    seed(store)
    store.upsert_event("u1", Event(title="Trivia night", start_date="2026-12-12", start_time="19:00"), "email", None)
    parsed = ParsedRequest(date_from="2026-12-12", date_to="2026-12-12")  # "something fun": no keywords
    app = make_recess(store, settings, FakeLLM(parsed=parsed))
    out = app.find("something fun", calendar=None, config=PipelineConfig(calendar=False, web=False, rerank=False))
    titles = [r["title"] for r in out["results"]]
    assert titles[-1] == "Trivia night"  # both outdoor items match the "Outdoors & hiking" interest first


def test_usage_is_logged(store, settings):
    seed(store)
    app = make_recess(store, settings, FakeLLM(parsed=ParsedRequest(date_from="2026-12-12", date_to="2026-12-12")))
    app.find("anything", calendar=FixedCalendar([]), config=PipelineConfig(web=False))
    assert {"user_id": "u1", "surface": "test", "action": "find", "n": 1} in store.usage_summary("u1")


def test_web_failure_is_reported_and_retried_next_time(store, settings):
    parsed = ParsedRequest(date_from="2026-12-12", date_to="2026-12-13")
    llm = FakeLLM(parsed=parsed)

    def broken(*args):
        llm.calls.append("web")
        raise RuntimeError("web search returned no text (web search errors: ['unavailable'])")
    llm.web_events = broken
    app = make_recess(store, settings, llm)
    out = app.find("something fun this weekend", calendar=FixedCalendar([]))
    assert any("Web search failed" in w and "unavailable" in w for w in out["warnings"])
    assert any("recess sync" in w for w in out["warnings"])  # tells a new user what to do next
    app.find("something fun this weekend", calendar=FixedCalendar([]))
    assert llm.calls.count("web") == 2  # a failure is never cached


def test_progress_is_reported_for_each_step(store, settings):
    seed(store)
    llm = FakeLLM(parsed=ParsedRequest(date_from="2026-12-12", date_to="2026-12-12"))
    steps: list[str] = []
    make_recess(store, settings, llm).find("anything", calendar=FixedCalendar([]), progress=steps.append)
    assert [s.split(" (")[0] for s in steps] == [
        "Understanding your request", "Checking your calendar", "Searching your saved things to do",
        "Searching the web", "Picking the best of 2 options"]
