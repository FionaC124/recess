from recess.ingest.gmail import html_to_text
from recess.ingest.sync import sync_inbox
from recess.ingest.webpage import events_from_jsonld

from conftest import FakeLLM


def test_html_to_text_keeps_event_links_and_drops_unsubscribe():
    html = '<p>Jazz night <a href="https://tix.example/jazz">Get tickets</a></p><a href="https://x/u">Unsubscribe</a><style>p{}</style>'
    text = html_to_text(html)
    assert "Get tickets <https://tix.example/jazz>" in text
    assert "https://x/u" not in text and "p{}" not in text


def test_jsonld_event_is_read_without_claude():
    html = """<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"MusicEvent",
      "name":"Rooftop Set","startDate":"2026-12-12T19:30:00-06:00","endDate":"2026-12-12T22:00:00-06:00",
      "location":{"@type":"Place","name":"The Roof","address":{"streetAddress":"1 Main St","addressLocality":"Chicago"}},
      "offers":[{"price":"15"},{"price":"25"}]}]}</script>"""
    [e] = events_from_jsonld(html, "https://lu.ma/rooftop")
    assert (e.title, e.start_date, e.start_time, e.end_time) == ("Rooftop Set", "2026-12-12", "19:30", "22:00")
    assert (e.venue, e.city, e.price_min, e.price_max) == ("The Roof", "Chicago", 15, 25)
    assert e.url == "https://lu.ma/rooftop"


class FakeGmail:
    def __init__(self, messages):
        self.messages = messages

    def list_candidates(self, days, max_messages=300):
        return list(self.messages)

    def summary(self, mid):
        return {"id": mid, "sender": f"{mid}@news.com", "subject": self.messages[mid][0], "date": "Thu", "snippet": ""}

    def body_text(self, mid):
        return self.messages[mid][1]


def test_sync_skips_non_events_extracts_events_and_never_reprocesses(store):
    gmail = FakeGmail({
        "m1": ("This weekend's events", "Lantern Walk | 2026-12-12\nCraft Fair | 2026-12-13"),
        "m2": ("40% off boots", "Sale ends Sunday"),
    })
    llm = FakeLLM()
    r = sync_inbox(store, gmail, llm, "u1")
    assert (r.emails_with_events, r.events_saved, r.skipped_not_events) == (1, 2, 1)
    assert store.sources("u1") == [{"sender": "m1@news.com", "emails": 1, "events": 2}]
    again = sync_inbox(store, gmail, llm, "u1")
    assert again.already_processed == 2 and llm.calls.count("extract") == 1
