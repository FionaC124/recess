"""Recess actions, shared by every surface (MCP connector, Chrome extension API, CLI).

Every action is logged to the usage table with the surface it came from.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime
from functools import cached_property
from zoneinfo import ZoneInfo

from .config import Settings
from .google_calendar import CalendarReader, GoogleCalendar, free_slots, window
from .ingest import webpage
from .ingest.sync import sync_inbox
from .llm import LLM
from .models import Preferences
from .quiz import apply_answers, quiz_for_client
from .search.pipeline import PipelineConfig, find_events
from .store import Store


class Recess:
    def __init__(self, settings: Settings, store: Store, llm: LLM, user_id: str,
                 google: dict | None = None, surface: str = "mcp"):
        self.settings = settings
        self.store = store
        self.llm = llm
        self.user_id = user_id
        self.surface = surface
        self._google = google  # {"gmail", "calendar", "people"} API services; loaded lazily if None
        store.ensure_user(user_id)

    # ---- Google, loaded on first use ----------------------------------------
    @cached_property
    def google(self) -> dict:
        if self._google is None:
            from .google_auth import load_credentials, services
            self._google = services(load_credentials(self.settings))
        return self._google

    @property
    def prefs(self) -> Preferences:
        return self.store.get_preferences(self.user_id)

    def calendar(self) -> GoogleCalendar:
        return GoogleCalendar(self.google["calendar"], self.prefs.timezone)

    def now(self) -> datetime:
        return datetime.now(ZoneInfo(self.prefs.timezone))

    def _log(self, action: str, **detail) -> None:
        self.store.log_usage(self.user_id, self.surface, action, detail)

    # ---- actions -------------------------------------------------------------
    def find(self, request: str, calendar: CalendarReader | None = None,
             config: PipelineConfig = PipelineConfig(), progress=lambda _msg: None) -> dict:
        if not self.prefs.quiz_completed_at:
            return {"needs_quiz": True,
                    "message": "Recommendations start after the quick quiz. Ask the user these questions, "
                               "then call save_quiz_answers.",
                    **quiz_for_client()}
        cal = calendar
        calendar_note = None
        if cal is None and config.calendar:
            try:
                cal = self.calendar()
            except Exception as exc:  # search still works without the calendar
                cal = None
                calendar_note = f"Calendar not used: {exc}"
        result = find_events(self.store, self.llm, self.user_id, request, self.now(), cal, config, progress)
        if calendar_note:
            result.warnings.insert(0, calendar_note)
        self._log("find", request=request, n_results=len(result.picks), sources=result.sources,
                  skipped_busy=len(result.removed_for_conflicts))
        return result.to_dict()

    def get_event(self, event_id: str) -> dict | None:
        ev = self.store.get_event(self.user_id, event_id)
        if ev:
            self._log("view_event", event_id=event_id)
        return ev.model_dump(exclude_none=True) if ev else None

    def availability(self, date_from: str, date_to: str) -> dict:
        p = self.prefs
        start, end = window(date_from, date_to, p.timezone)
        busy = self.calendar().busy(start, end)
        slots = free_slots(busy, date_from, date_to, p.timezone, p.travel_buffer_min)
        return {
            "busy": [{"title": b.title, "start": b.start.isoformat(), "end": b.end.isoformat()} for b in busy],
            "free": [s.describe() for s in slots],
        }

    def add_to_calendar(self, event_id: str, invite_emails: list[str] | None = None) -> dict:
        ev = self.store.get_event(self.user_id, event_id)
        if ev is None:
            return {"error": f"No event with id {event_id}"}
        out = self.calendar().add_event(ev, invite_emails or [])
        self._log("add_to_calendar", event_id=event_id, n_invited=len(invite_emails or []))
        return {"title": ev.title, **out}

    def find_contact(self, name: str) -> list[dict]:
        from .contacts import Contacts
        matches = Contacts(self.google["people"]).find(name)
        self._log("find_contact", n_matches=len(matches))
        return matches

    def save_url(self, url: str) -> dict:
        html = webpage.fetch(url)
        return self.save_html(html, url)

    def save_html(self, html: str, url: str | None) -> dict:
        """Used by save_event_from_url, and by the extension, which sends the page it's on."""
        events = webpage.events_from_jsonld(html, url)
        method = "schema.org"
        if not events:
            events = self.llm.extract(webpage.page_text(html)[:200_000], f"Web page: {url}", self.prefs)
            method = "claude"
        ids = [self.store.upsert_event(self.user_id, ev, "saved", url) for ev in events]
        self._log("save_page", n_events=len(ids), method=method)
        return {"saved": [{"id": i, "title": e.title, "date": e.start_date} for i, e in zip(ids, events)],
                "method": method}

    def sync(self, days: int = 30) -> dict:
        from .ingest.gmail import Gmail
        report = sync_inbox(self.store, Gmail(self.google["gmail"]), self.llm, self.user_id, days)
        self._log("sync", **{k: v for k, v in asdict(report).items() if k != "errors"},
                  n_errors=len(report.errors))
        return asdict(report)

    def quiz(self) -> dict:
        return {"completed": bool(self.prefs.quiz_completed_at), **quiz_for_client()}

    def save_quiz(self, answers: dict) -> dict:
        prefs = apply_answers(self.prefs, answers)  # raises QuizError with a clear message if invalid
        self.store.set_preferences(self.user_id, prefs)
        self._log("quiz_completed", answered=sorted(k for k, v in answers.items() if v))
        return {"saved": True, "profile": prefs.profile()}

    def set_preferences(self, **changes) -> dict:
        p = self.prefs.model_copy(update={k: v for k, v in changes.items() if v is not None})
        Preferences.model_validate(p.model_dump())
        ZoneInfo(p.timezone)  # raises if the timezone name is wrong
        self.store.set_preferences(self.user_id, p)
        self._log("set_preferences", fields=sorted(k for k, v in changes.items() if v is not None))
        return p.model_dump()

    def stats(self) -> dict:
        today = date.today().isoformat()
        return {
            "events_total": self.store.count_events(self.user_id),
            "events_upcoming": self.store.count_events(self.user_id, upcoming_from=today),
            "last_sync": self.store.last_sync(self.user_id),
            "usage": self.store.usage_summary(self.user_id),
        }
