from recess.models import Event, ParsedRequest


def ev(**kw):
    base = dict(title="Winter Night Market", start_date="2026-12-12", start_time="17:00",
                venue="Logan Square Plaza", categories=["markets"])
    return Event(**{**base, **kw})


def test_same_event_from_two_emails_is_merged(store):
    a = store.upsert_event("u1", ev(price_min=None), "email", "a@news.com")
    b = store.upsert_event("u1", ev(title="WINTER NIGHT MARKET!", price_min=5, categories=["food"]), "email", "b@news.com")
    assert a == b
    merged = store.get_event("u1", a)
    assert merged.price_min == 5                      # missing field filled in
    assert set(merged.categories) == {"markets", "food"}
    assert store.count_events("u1") == 1


def test_events_are_private_per_user(store):
    eid = store.upsert_event("u1", ev(), "email", None)
    assert store.get_event("u2", eid) is None


def test_search_filters_dates_and_price_and_ranks_keywords_first(store):
    store.upsert_event("u1", ev(title="Jazz brunch", start_date="2026-12-12", price_min=40, categories=["music"]), "email", None)
    store.upsert_event("u1", ev(title="Free gallery walk", start_date="2026-12-13", is_free=True, categories=["art"]), "email", None)
    store.upsert_event("u1", ev(title="Garden lantern walk", start_date="2026-12-13", price_min=15, categories=["outdoors"]), "email", None)
    store.upsert_event("u1", ev(title="Next month gala", start_date="2027-01-20", price_min=10), "email", None)
    p = ParsedRequest(date_from="2026-12-12", date_to="2026-12-13", max_price=20, keywords=["garden", "outdoor"])
    titles = [e.title for e in store.search("u1", p)]
    assert titles[0] == "Garden lantern walk"
    assert "Jazz brunch" not in titles              # over budget
    assert "Next month gala" not in titles          # out of range
    assert "Free gallery walk" in titles            # passes filters, ranked after keyword hits


def test_free_only(store):
    store.upsert_event("u1", ev(title="Paid thing", price_min=12), "email", None)
    store.upsert_event("u1", ev(title="Free thing", is_free=True), "email", None)
    p = ParsedRequest(date_from="2026-12-12", date_to="2026-12-12", free_only=True)
    assert [e.title for e in store.search("u1", p)] == ["Free thing"]


def test_multi_day_event_overlapping_window_is_found(store):
    store.upsert_event("u1", ev(title="Holiday lights", start_date="2026-12-01", end_date="2026-12-31"), "email", None)
    p = ParsedRequest(date_from="2026-12-12", date_to="2026-12-12")
    assert [e.title for e in store.search("u1", p)] == ["Holiday lights"]


def test_v01_database_is_upgraded_in_place(tmp_path):
    import sqlite3

    from recess.store import Store

    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE events (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, title TEXT NOT NULL,
            start_date TEXT NOT NULL, start_time TEXT, end_date TEXT, end_time TEXT, venue TEXT,
            neighborhood TEXT, address TEXT, city TEXT, price_min REAL, price_max REAL, is_free INTEGER,
            categories TEXT NOT NULL DEFAULT '[]', url TEXT, description TEXT, source_type TEXT NOT NULL,
            source_name TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL);
        CREATE VIRTUAL TABLE events_fts USING fts5(id UNINDEXED, user_id UNINDEXED, title, venue,
            neighborhood, categories, description);
        INSERT INTO events VALUES ('e1','u1','Lantern walk','2026-12-12',NULL,NULL,NULL,NULL,NULL,NULL,NULL,
            NULL,NULL,NULL,'["outdoors"]',NULL,NULL,'email',NULL,'t','t');
    """)
    old.close()
    s = Store(path)
    [e] = s.search("u1", ParsedRequest(date_from="2026-12-12", date_to="2026-12-12", keywords=["lantern"]))
    assert (e.title, e.kind) == ("Lantern walk", "event")
