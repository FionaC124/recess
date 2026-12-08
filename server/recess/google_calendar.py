"""Google Calendar: read busy time, compute free slots, add events and send invites."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from .models import Event

DAY_START = time(8, 0)
DAY_END = time(23, 0)
DEFAULT_DURATION = timedelta(hours=2)


@dataclass(frozen=True)
class Busy:
    start: datetime
    end: datetime
    title: str = "busy"


@dataclass(frozen=True)
class Slot:
    start: datetime
    end: datetime

    def describe(self) -> str:
        return f"{self.start:%a %b %d}, {_clock(self.start)}-{_clock(self.end)}"


def _clock(dt: datetime) -> str:
    return dt.strftime("%I:%M%p").lstrip("0").replace(":00", "").lower()


class CalendarReader(Protocol):
    def busy(self, start: datetime, end: datetime) -> list[Busy]: ...


# ---- pure time math (tested without Google) ---------------------------------

def window(date_from: str, date_to: str, tz: str) -> tuple[datetime, datetime]:
    z = ZoneInfo(tz)
    d0, d1 = date.fromisoformat(date_from), date.fromisoformat(date_to)
    return datetime.combine(d0, time.min, z), datetime.combine(d1 + timedelta(days=1), time.min, z)


def free_slots(busy: list[Busy], date_from: str, date_to: str, tz: str,
               buffer_min: int = 30, min_slot_min: int = 60) -> list[Slot]:
    """Free time per day between 8am and 11pm, with a travel buffer around each busy block."""
    z = ZoneInfo(tz)
    pad = timedelta(minutes=buffer_min)
    blocks = sorted((b.start - pad, b.end + pad) for b in busy)
    slots: list[Slot] = []
    d = date.fromisoformat(date_from)
    last = date.fromisoformat(date_to)
    while d <= last:
        cursor = datetime.combine(d, DAY_START, z)
        day_end = datetime.combine(d, DAY_END, z)
        for b_start, b_end in blocks:
            if b_end <= cursor or b_start >= day_end:
                continue
            if b_start > cursor:
                slots.append(Slot(cursor, min(b_start, day_end)))
            cursor = max(cursor, b_end)
        if cursor < day_end:
            slots.append(Slot(cursor, day_end))
        d += timedelta(days=1)
    return [s for s in slots if (s.end - s.start) >= timedelta(minutes=min_slot_min)]


def event_span(event: Event, tz: str) -> tuple[datetime, datetime] | None:
    """Start and end of a timed event; None when the event has no start time."""
    if not event.start_time:
        return None
    z = ZoneInfo(tz)
    start = datetime.combine(date.fromisoformat(event.start_date), time.fromisoformat(event.start_time), z)
    if event.end_time:
        end_day = date.fromisoformat(event.end_date or event.start_date)
        end = datetime.combine(end_day, time.fromisoformat(event.end_time), z)
        if end <= start:
            end += timedelta(days=1)
    else:
        end = start + DEFAULT_DURATION
    return start, end


def conflicts(event: Event, busy: list[Busy], tz: str, buffer_min: int = 30) -> Busy | None:
    """The busy block this event overlaps (including travel buffer), if any."""
    span = event_span(event, tz)
    if span is None:
        return None
    start, end = span
    pad = timedelta(minutes=buffer_min)
    for b in busy:
        if start < b.end + pad and end > b.start - pad:
            return b
    return None


def in_time_of_day(event: Event, time_of_day: str) -> bool:
    if time_of_day == "any" or not event.start_time:
        return True
    hour = int(event.start_time[:2])
    return {
        "morning": 5 <= hour < 12,
        "afternoon": 12 <= hour < 17,
        "evening": 17 <= hour < 21,
        "night": hour >= 20 or hour < 3,
    }[time_of_day]


# ---- Google API wrapper -----------------------------------------------------

class GoogleCalendar:
    def __init__(self, service, tz: str):
        self.service = service
        self.tz = tz

    def busy(self, start: datetime, end: datetime) -> list[Busy]:
        """Timed events you haven't declined and that are marked busy. All-day events don't block."""
        out: list[Busy] = []
        page_token = None
        while True:
            resp = self.service.events().list(
                calendarId="primary", timeMin=start.isoformat(), timeMax=end.isoformat(),
                singleEvents=True, orderBy="startTime", pageToken=page_token, maxResults=250,
            ).execute()
            for item in resp.get("items", []):
                if item.get("transparency") == "transparent":
                    continue
                if any(a.get("self") and a.get("responseStatus") == "declined" for a in item.get("attendees", [])):
                    continue
                s, e = item["start"].get("dateTime"), item["end"].get("dateTime")
                if not s or not e:
                    continue
                out.append(Busy(datetime.fromisoformat(s), datetime.fromisoformat(e), item.get("summary", "busy")))
            page_token = resp.get("nextPageToken")
            if not page_token:
                return out

    def add_event(self, event: Event, invite_emails: list[str] | None = None) -> dict:
        body: dict = {
            "summary": event.title,
            "location": ", ".join(p for p in [event.venue, event.address] if p) or None,
            "description": "\n".join(p for p in [event.description, event.url, "Added by Recess"] if p),
        }
        span = event_span(event, self.tz)
        if span:
            body["start"] = {"dateTime": span[0].isoformat(), "timeZone": self.tz}
            body["end"] = {"dateTime": span[1].isoformat(), "timeZone": self.tz}
        else:
            last = date.fromisoformat(event.end_date or event.start_date) + timedelta(days=1)
            body["start"] = {"date": event.start_date}
            body["end"] = {"date": last.isoformat()}
        if invite_emails:
            body["attendees"] = [{"email": e} for e in invite_emails]
        created = self.service.events().insert(
            calendarId="primary", body=body, sendUpdates="all" if invite_emails else "none",
        ).execute()
        return {"calendar_event_id": created["id"], "link": created.get("htmlLink"),
                "invited": invite_emails or []}


class FixedCalendar:
    """Busy blocks from a fixture: used by tests and evals so runs are repeatable."""

    def __init__(self, busy: list[Busy]):
        self._busy = busy

    def busy(self, start: datetime, end: datetime) -> list[Busy]:
        return [b for b in self._busy if b.end > start and b.start < end]
