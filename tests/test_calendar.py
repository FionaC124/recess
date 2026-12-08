from datetime import datetime
from zoneinfo import ZoneInfo

from recess.google_calendar import Busy, conflicts, free_slots, in_time_of_day
from recess.models import Event

TZ = "America/Chicago"
Z = ZoneInfo(TZ)


def busy(h1, h2, day=12, title="brunch"):
    return Busy(datetime(2026, 12, day, h1, tzinfo=Z), datetime(2026, 12, day, h2, tzinfo=Z), title)


def test_busy_morning_leaves_afternoon_free():
    slots = free_slots([busy(10, 12)], "2026-12-12", "2026-12-12", TZ, buffer_min=30)
    assert [(s.start.hour, s.start.minute, s.end.hour, s.end.minute) for s in slots] == [
        (8, 0, 9, 30), (12, 30, 23, 0)]
    assert slots[1].describe() == "Sat Dec 12, 12:30pm-11pm"


def test_event_overlapping_busy_time_or_buffer_conflicts():
    b = [busy(10, 12)]
    assert conflicts(Event(title="x", start_date="2026-12-12", start_time="11:00"), b, TZ)
    assert conflicts(Event(title="x", start_date="2026-12-12", start_time="12:15"), b, TZ)  # inside travel buffer
    assert not conflicts(Event(title="x", start_date="2026-12-12", start_time="14:00"), b, TZ)
    assert not conflicts(Event(title="x", start_date="2026-12-12"), b, TZ)  # no time: can't tell


def test_time_of_day():
    e = Event(title="x", start_date="2026-12-12", start_time="14:30")
    assert in_time_of_day(e, "afternoon") and not in_time_of_day(e, "morning")
