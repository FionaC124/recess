"""Data shapes shared by ingest, search, the MCP server and evals."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal["event", "class", "showing", "deal", "activity"]
KINDS: tuple[str, ...] = ("event", "class", "showing", "deal", "activity")


class Event(BaseModel):
    """One thing to do: an event, a class session, a showtime, a deal, or an ongoing activity."""

    kind: Kind = Field("event", description=(
        "event: a one-off happening (concert, market, talk). class: one session of a class (pilates, "
        "pottery, run club). showing: a film or performance showtime. deal: a limited-time offer you "
        "use in person or locally (BOGO burrito, happy hour, intro class pass). activity: something "
        "open over a date range (exhibit, pop-up, seasonal attraction)."))
    title: str = Field(description="Short and specific, e.g. 'BOGO burritos at Chipotle', 'Mat Pilates (beginner)'")
    brand: str | None = Field(None, description="Business or chain behind it, e.g. Chipotle, AMC, CorePower")
    start_date: str = Field(description="YYYY-MM-DD. For deals and activities: the first day it's available")
    start_time: str | None = Field(None, description="HH:MM, 24-hour, local time. Leave empty for deals or all-day things")
    end_date: str | None = Field(None, description="YYYY-MM-DD. Last day, if different from start_date (deals: expiry)")
    end_time: str | None = Field(None, description="HH:MM, 24-hour, local time")
    venue: str | None = Field(None, description="Place name, or e.g. 'Any Chipotle location' for chain-wide deals")
    neighborhood: str | None = None
    address: str | None = None
    city: str | None = None
    price_min: float | None = Field(None, description="Lowest price in local currency; 0 if free")
    price_max: float | None = None
    is_free: bool | None = None
    categories: list[str] = Field(default_factory=list, description=(
        "e.g. music, comedy, movies, food, drinks, fitness, sports, outdoors, art, markets, shopping, "
        "crafts, coffee, learning, social, family, nightlife"))
    url: str | None = None
    description: str | None = Field(None, description="One or two sentences; for deals, the terms")


class ExtractedEvents(BaseModel):
    events: list[Event]


class StoredEvent(Event):
    id: str
    source_type: Literal["email", "web", "saved"]
    source_name: str | None = None


class TriageDecision(BaseModel):
    id: str
    has_events: bool


class TriageResult(BaseModel):
    decisions: list[TriageDecision]


class ParsedRequest(BaseModel):
    """Hard filters and keywords pulled out of a natural-language request."""

    date_from: str = Field(description="YYYY-MM-DD")
    date_to: str = Field(description="YYYY-MM-DD, inclusive")
    time_of_day: Literal["any", "morning", "afternoon", "evening", "night"] = "any"
    max_price: float | None = None
    free_only: bool = False
    area: str | None = Field(None, description="Neighborhood or area the user named, if any")
    kinds: list[Kind] = Field(default_factory=list, description="Only when the user clearly asked for a type, e.g. 'a deal', 'a class', 'a movie'")
    categories: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list, description="Words likely to appear in matching listings")


class RankedPick(BaseModel):
    id: str
    reason: str = Field(description="One short sentence on why it fits; mention timing when the calendar matters")


class RerankResult(BaseModel):
    picks: list[RankedPick]


class Preferences(BaseModel):
    """The user's profile, mostly filled in by the quiz (see quiz.py)."""

    city: str | None = None
    region: str | None = None
    country: str | None = None
    timezone: str = "America/Los_Angeles"
    home_area: str | None = None
    interests: list[str] = Field(default_factory=list)
    hobbies: list[str] = Field(default_factory=list)
    budget_max: float | None = None          # typical spend per outing; None = flexible
    deal_types: list[str] = Field(default_factory=list)
    vibe: list[str] = Field(default_factory=list)
    company: list[str] = Field(default_factory=list)
    preferred_times: list[str] = Field(default_factory=list)
    travel_range: str | None = None
    avoid: str | None = None
    travel_buffer_min: int = 30
    quiz_completed_at: str | None = None

    def profile(self) -> str:
        """Plain-language profile for Claude prompts."""
        budget = "free only" if self.budget_max == 0 else (
            f"usually under ${self.budget_max:g}" if self.budget_max else "flexible")
        lines = [
            f"City: {self.city or 'unknown'}" + (f" (home area: {self.home_area})" if self.home_area else ""),
            f"Interests: {', '.join(self.interests) or 'not given'}",
            f"Hobbies: {', '.join(self.hobbies) or 'not given'}",
            f"Budget: {budget}",
            f"Wants deals on: {', '.join(self.deal_types) or 'no deals'}",
            f"Vibe: {', '.join(self.vibe) or 'any'}; usually goes: {', '.join(self.company) or 'any'}",
            f"Best times: {', '.join(self.preferred_times) or 'any'}; will travel: {self.travel_range or 'anywhere in the city'}",
        ]
        if self.avoid:
            lines.append(f"Avoid: {self.avoid}")
        return "\n".join(lines)
