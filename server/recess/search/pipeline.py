"""find_events: the one search path behind the Claude connector, the extension and the evals.

Finds "things to do" of every kind: events, class sessions, showtimes, deals and ongoing activities.

parse -> availability -> retrieve -> web -> hard filters -> rerank
Each step can be switched off, so the eval can measure what each one adds.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from ..google_calendar import Busy, CalendarReader, conflicts, free_slots, in_time_of_day, window
from ..llm import LLM
from ..models import Event, ParsedRequest, Preferences, StoredEvent
from ..store import Store

WEB_CACHE_HOURS = 12


@dataclass(frozen=True)
class PipelineConfig:
    parse: bool = True
    calendar: bool = True
    web: bool = True
    rerank: bool = True
    k: int = 5
    candidates: int = 40


@dataclass
class Pick:
    event: StoredEvent
    reason: str
    fits_calendar: bool | None

    def to_dict(self) -> dict:
        ev = {k: v for k, v in self.event.model_dump().items() if v not in (None, [], "")}
        return {**ev, "why": self.reason, "fits_calendar": self.fits_calendar}


@dataclass
class FindResult:
    request: str
    filters: ParsedRequest
    free_time: list[str]
    picks: list[Pick]
    removed_for_conflicts: list[dict] = field(default_factory=list)
    sources: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            **({"warnings": self.warnings} if self.warnings else {}),
            "request": self.request,
            "filters": self.filters.model_dump(exclude_defaults=True),
            "free_time": self.free_time,
            "results": [p.to_dict() for p in self.picks],
            "skipped_because_busy": self.removed_for_conflicts,
            "sources": self.sources,
        }


def baseline_parse(request: str, now: datetime) -> ParsedRequest:
    """No-LLM fallback (and eval baseline): next 7 days, every word is a keyword."""
    today = now.date()
    words = [w for w in re.findall(r"[a-zA-Z]+", request.lower()) if len(w) > 2]
    return ParsedRequest(date_from=today.isoformat(), date_to=(today + timedelta(days=7)).isoformat(),
                         keywords=words)


def find_events(store: Store, llm: LLM, user_id: str, request: str, now: datetime,
                calendar: CalendarReader | None = None, config: PipelineConfig = PipelineConfig(),
                progress: Callable[[str], None] = lambda _msg: None) -> FindResult:
    prefs = store.get_preferences(user_id)
    warnings: list[str] = []

    # 1. parse
    if config.parse:
        progress("Understanding your request")
    parsed = llm.parse_request(request, now, prefs) if config.parse else baseline_parse(request, now)
    if parsed.date_from < now.date().isoformat():
        parsed.date_from = now.date().isoformat()

    # 2. availability
    busy: list[Busy] = []
    free_time: list[str] = []
    checked_calendar = calendar is not None and config.calendar
    if checked_calendar:
        progress("Checking your calendar")
        start, end = window(parsed.date_from, parsed.date_to, prefs.timezone)
        busy = calendar.busy(start, end)
        free_time = [s.describe() for s in free_slots(busy, parsed.date_from, parsed.date_to,
                                                         prefs.timezone, prefs.travel_buffer_min)]

    # 3. retrieve from the user's index (inbox + saved pages + earlier web finds).
    progress("Searching your saved things to do")
    #    Open requests ("something fun") have no keywords, so the quiz interests steer retrieval.
    candidates = store.search(user_id, parsed, limit=config.candidates,
                              boost=[*prefs.interests, *prefs.hobbies])
    sources = {"index": len(candidates), "web": 0}

    # 4. web
    if config.web and prefs.city:
        progress("Searching the web (this is the slow part, up to a minute or two)")
        web_ids, web_warning = _web_search(store, llm, user_id, request, parsed, prefs)
        if web_warning:
            warnings.append(web_warning)
        have = {c.id for c in candidates}
        for eid in web_ids:
            if eid not in have:
                ev = store.get_event(user_id, eid)
                if ev:
                    candidates.append(ev)
                    have.add(eid)
                    sources["web"] += 1

    # 5. hard filters: date, price, time of day, calendar conflicts
    kept: list[StoredEvent] = []
    removed: list[dict] = []
    for ev in candidates:
        if not _passes_filters(ev, parsed):
            continue
        if config.parse and not in_time_of_day(ev, parsed.time_of_day):
            continue
        clash = conflicts(ev, busy, prefs.timezone, prefs.travel_buffer_min) if busy else None
        if clash:
            removed.append({"title": ev.title, "busy_with": clash.title})
            continue
        kept.append(ev)

    # 6. rerank
    def fits(ev: Event) -> bool | None:
        # Clashing events were removed above, so a timed event that survived fits the calendar.
        return True if checked_calendar and ev.start_time else None

    by_id = {e.id: e for e in kept}
    if config.rerank and kept:
        progress(f"Picking the best of {len(kept)} options")
        ranked = llm.rerank(request, prefs, free_time, kept, config.k)
        picks = [Pick(by_id[p.id], p.reason, fits(by_id[p.id]))
                 for p in ranked.picks if p.id in by_id][: config.k]
    else:
        picks = [Pick(e, "keyword and date match", fits(e)) for e in kept[: config.k]]

    if not candidates:
        warnings.append("Nothing found yet. Import your emails with `recess sync`, or try a broader request.")
    return FindResult(request, parsed, free_time, picks, removed, sources, warnings)


def _passes_filters(ev: Event, parsed: ParsedRequest) -> bool:
    start = ev.start_date
    end = ev.end_date or ev.start_date
    if start > parsed.date_to or end < parsed.date_from:
        return False
    if parsed.kinds and ev.kind not in parsed.kinds:
        return False
    if parsed.free_only and not (ev.is_free or ev.price_min == 0):
        return False
    if parsed.max_price is not None and ev.price_min is not None and not ev.is_free:
        if ev.price_min > parsed.max_price:
            return False
    return True


def _web_search(store: Store, llm: LLM, user_id: str, request: str, parsed: ParsedRequest,
                prefs: Preferences) -> tuple[list[str], str | None]:
    """Event ids found on the web, plus a warning to show if something went wrong.

    Web search is a bonus, so a failure never stops the search, but it's always reported.
    Only non-empty results are cached, so an empty or failed search is retried next time.
    """
    key = hashlib.sha1(
        f"{user_id}|{prefs.city}|{parsed.date_from}|{parsed.date_to}|{request.lower().strip()}".encode()
    ).hexdigest()
    cached = store.cache_get(key, WEB_CACHE_HOURS)
    if cached:
        return cached, None
    try:
        events = llm.web_events(request, parsed, prefs)
    except Exception as exc:
        return [], f"Web search failed: {type(exc).__name__}: {exc}"
    ids = [store.upsert_event(user_id, ev, "web", _domain(ev.url)) for ev in events
           if _valid_date(ev.start_date)]
    if not ids:
        return [], "Web search ran but found nothing usable for those dates."
    store.cache_put(key, ids)
    return ids, None


def _valid_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _domain(url: str | None) -> str | None:
    m = re.match(r"https?://(?:www\.)?([^/]+)", url or "")
    return m.group(1) if m else None
