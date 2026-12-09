"""Every Claude call the product makes, in one place so tests can swap in a fake."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Protocol, TypeVar

import anthropic
from pydantic import BaseModel

from .models import (
    Event, ExtractedEvents, ParsedRequest, Preferences, RerankResult, StoredEvent, TriageResult,
)

T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLM(Protocol):
    def triage(self, emails: list[dict], prefs: Preferences) -> set[str]: ...
    def extract(self, text: str, context: str, prefs: Preferences) -> list[Event]: ...
    def parse_request(self, request: str, now: datetime, prefs: Preferences) -> ParsedRequest: ...
    def rerank(self, request: str, prefs: Preferences, free_time: list[str],
               candidates: list[StoredEvent], k: int) -> RerankResult: ...
    def web_events(self, request: str, parsed: ParsedRequest, prefs: Preferences) -> list[Event]: ...


class ClaudeLLM:
    def __init__(self, model: str, client: anthropic.Anthropic | None = None):
        self.model = model
        self.client = client or anthropic.Anthropic()

    # ---- helpers -----------------------------------------------------------
    def _parse(self, schema: type[T], system: str, user: str, effort: str = "medium",
               max_tokens: int = 16000) -> T:
        response = self.client.beta.messages.parse(
            model=self.model,
            max_tokens=max_tokens,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            output_config={"effort": effort},
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            raise RuntimeError(f"Claude returned no usable output (stop_reason={response.stop_reason})")
        return response.parsed_output

    # ---- ingest ------------------------------------------------------------
    def triage(self, emails: list[dict], prefs: Preferences) -> set[str]:
        """emails: [{id, sender, subject, snippet}] -> ids worth extracting things to do from."""
        result = self._parse(
            TriageResult,
            system=(
                "You sort promotional emails for someone looking for things to do. Mark has_events=true when "
                "the email offers something they could go do or use, in or near their city or online, within "
                "roughly the next month: events, classes or sessions, film or show times, openings and pop-ups, "
                "or limited-time deals of a type the user wants (see their profile). A deal counts only if it "
                "matches one of their deal types; 'Shopping sales' covers retail sales, and without it retail "
                "sales are false. Shipping notices, receipts, account emails, newsletters with no offer or "
                "happening, and promos for places far away are false."
            ),
            user=f"{prefs.profile()}\n\nEmails:\n{json.dumps(emails, ensure_ascii=False)}",
            effort="low",
        )
        return {d.id for d in result.decisions if d.has_events}

    def extract(self, text: str, context: str, prefs: Preferences) -> list[Event]:
        result = self._parse(
            ExtractedEvents,
            system=(
                "Extract every distinct thing to do from the content, setting kind for each: events, class "
                "sessions, showtimes, deals and ongoing activities. Resolve relative dates ('this Saturday') "
                "using the date the content was sent. Use 24-hour HH:MM times in local time. "
                "Deals: start_date is the first valid day and end_date the expiry; leave times empty unless "
                "the deal has hours (e.g. happy hour 4-6pm); put the brand in brand; venue is the specific "
                "location or 'Any <brand> location'; put the terms in description. "
                "Classes on a repeating schedule: list each dated session within 30 days of the send date. "
                "If a price is not stated, leave price fields empty; set is_free only when it says free. "
                "Prefer the item's own link over unsubscribe or tracking links. Skip things clearly far from "
                "the user's city unless online or chain-wide. Return an empty list if there is nothing."
            ),
            user=f"{prefs.profile()}\n{context}\n\n---\n{text}",
        )
        return result.events

    # ---- search ------------------------------------------------------------
    def parse_request(self, request: str, now: datetime, prefs: Preferences) -> ParsedRequest:
        return self._parse(
            ParsedRequest,
            system=(
                "Turn a request for things to do into search filters. Today's date and weekday are given; "
                "'this weekend' means the coming Friday to Sunday (or the current one if today is Fri-Sun). "
                "With no date mentioned, search the next 7 days. Only set max_price, free_only, area, kinds or "
                "time_of_day when the user asked for them (e.g. kinds=['deal'] for 'any deals on food?', "
                "kinds=['showing'] for 'a movie'). Keywords should be words listings would use, including "
                "close synonyms (e.g. 'outdoorsy' -> outdoor, hike, park, garden; 'cheap eats' -> deal, bogo, "
                "happy hour). Leave keywords empty for open requests like 'something fun'."
            ),
            user=f"Today: {now:%A %Y-%m-%d %H:%M}\nCity: {prefs.city or 'unknown'}\nRequest: {request}",
            effort="low",
        )

    def rerank(self, request: str, prefs: Preferences, free_time: list[str],
               candidates: list[StoredEvent], k: int) -> RerankResult:
        listing = [
            {k2: v for k2, v in c.model_dump().items()
             if v not in (None, [], "") and k2 not in ("source_name",)}
            for c in candidates
        ]
        return self._parse(
            RerankResult,
            system=(
                f"Pick up to {k} things that best match the request, best first. Respect every explicit "
                "constraint (date, time of day, price, area, type). Prefer things inside the user's free time. "
                "For an open request ('something fun'), lean on their profile: interests, hobbies, budget, vibe, "
                "best times and things to avoid; mix types when it helps (an event, a class, a deal). For deals "
                "and other things with no fixed time, suggest when to go from their free time. Each reason is "
                "one short sentence and mentions timing when the calendar matters. Only use ids from the list. "
                "Return fewer picks rather than weak matches."
            ),
            user=(
                f"Request: {request}\n{prefs.profile()}\n"
                f"Free time: {'; '.join(free_time) or 'calendar not available'}\n\n"
                f"Candidates:\n{json.dumps(listing, ensure_ascii=False)}"
            ),
        )

    def web_events(self, request: str, parsed: ParsedRequest, prefs: Preferences) -> list[Event]:
        """Search the web with Claude's web search tool, then turn what it found into Event records."""
        location = {"type": "approximate", "timezone": prefs.timezone}
        for key in ("city", "region", "country"):
            if getattr(prefs, key):
                location[key] = getattr(prefs, key)
        messages: list[dict] = [{
            "role": "user",
            "content": (
                f"Find specific things to do in or near {prefs.city} between {parsed.date_from} and "
                f"{parsed.date_to} that match this request: {request}\n"
                f"About the person:\n{prefs.profile()}\n"
                "Look for events, class sessions (e.g. pilates, pottery), movie or show times, and limited-time "
                "local deals (food and drink specials, BOGO offers) that suit them. List up to 10. For each give: "
                "type, title, brand, date (or valid dates for deals), start and end time, venue, neighborhood, "
                "address, price or deal terms, and the page URL. Only include things confirmed for that date range."
            ),
        }]
        tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 3, "user_location": location}]
        client = self.client.with_options(timeout=150, max_retries=1)  # don't leave the user waiting forever
        response = None
        for _ in range(3):  # continue if the server pauses a long search turn
            response = client.beta.messages.create(
                model=self.model, max_tokens=16000, betas=[FALLBACK_BETA], fallbacks="default",
                output_config={"effort": "low"}, tools=tools, messages=messages,
            )
            if response.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": response.content})
        if response is None or response.stop_reason == "refusal":
            raise RuntimeError(f"Claude declined the web search (stop_reason={getattr(response, 'stop_reason', None)})")
        tool_errors = [getattr(b.content, "error_code", "unknown") for b in response.content
                       if b.type == "web_search_tool_result" and not isinstance(b.content, list)]
        found = "\n".join(b.text for b in response.content if b.type == "text")
        if not found.strip():
            detail = f"web search errors: {tool_errors}" if tool_errors else f"stop_reason={response.stop_reason}"
            raise RuntimeError(f"web search returned no text ({detail})")
        return self.extract(found, context="Source: web search results", prefs=prefs)
