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
        """emails: [{id, sender, subject, snippet}] -> ids that list events near the user."""
        result = self._parse(
            TriageResult,
            system=(
                "You sort promotional emails. An email 'has_events' only if it advertises one or more "
                "specific events with a date (concerts, classes, markets, talks, parties, screenings, "
                "races, tastings, openings...) that a person could attend in or near the user's city, "
                "or online. Sales, product launches, shipping notices and generic brand promos are not events."
            ),
            user=f"User's city: {prefs.city or 'unknown'}\n\nEmails:\n{json.dumps(emails, ensure_ascii=False)}",
            effort="low",
        )
        return {d.id for d in result.decisions if d.has_events}

    def extract(self, text: str, context: str, prefs: Preferences) -> list[Event]:
        result = self._parse(
            ExtractedEvents,
            system=(
                "Extract every distinct event from the content. Resolve relative dates ('this Saturday') "
                "using the date the content was sent. Use 24-hour HH:MM times in the event's local time. "
                "If a price is not stated, leave price fields empty; set is_free only when the content says "
                "free. Prefer the event's own link over unsubscribe or tracking links when both appear. "
                "Skip events that are clearly far from the user's city unless they are online. "
                "Return an empty list if there are no events."
            ),
            user=f"User's city: {prefs.city or 'unknown'}\n{context}\n\n---\n{text}",
        )
        return result.events

    # ---- search ------------------------------------------------------------
    def parse_request(self, request: str, now: datetime, prefs: Preferences) -> ParsedRequest:
        return self._parse(
            ParsedRequest,
            system=(
                "Turn a request for things to do into search filters. Today's date and weekday are given; "
                "'this weekend' means the coming Friday to Sunday (or the current one if today is Fri-Sun). "
                "With no date mentioned, search the next 7 days. Only set max_price, free_only, area or "
                "time_of_day when the user asked for them. Keywords should be words event listings would "
                "use, including close synonyms (e.g. 'outdoorsy' -> outdoor, hike, park, garden)."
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
                f"Pick up to {k} events that best match the request, best first. Respect every explicit "
                "constraint (date, time of day, price, area). Prefer events that fit inside the user's free "
                "time. Use the user's interests only to break ties. Each reason is one short sentence and "
                "mentions timing when the calendar matters. Only use ids from the list. Return fewer picks "
                "rather than weak matches."
            ),
            user=(
                f"Request: {request}\nCity: {prefs.city}\nInterests: {', '.join(prefs.interests) or 'none given'}\n"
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
                f"Find specific upcoming events in or near {prefs.city} between {parsed.date_from} and "
                f"{parsed.date_to} that match: {request}\n"
                "List up to 10 events. For each give: title, date, start and end time, venue, neighborhood, "
                "address, price, and the event page URL. Only include events with a confirmed date in that range."
            ),
        }]
        tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 4, "user_location": location}]
        response = None
        for _ in range(4):  # continue if the server pauses a long search turn
            response = self.client.beta.messages.create(
                model=self.model, max_tokens=16000, betas=[FALLBACK_BETA], fallbacks="default",
                output_config={"effort": "medium"}, tools=tools, messages=messages,
            )
            if response.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": response.content})
        if response is None or response.stop_reason == "refusal":
            return []
        found = "\n".join(b.text for b in response.content if b.type == "text")
        if not found.strip():
            return []
        return self.extract(found, context="Source: web search results", prefs=prefs)
