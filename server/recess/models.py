"""Data shapes shared by ingest, search, the MCP server and evals."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Event(BaseModel):
    """One event, as extracted from an email, a web page or a web search."""

    title: str
    start_date: str = Field(description="YYYY-MM-DD")
    start_time: str | None = Field(None, description="HH:MM, 24-hour, local time")
    end_date: str | None = Field(None, description="YYYY-MM-DD, only if different from start_date")
    end_time: str | None = Field(None, description="HH:MM, 24-hour, local time")
    venue: str | None = None
    neighborhood: str | None = None
    address: str | None = None
    city: str | None = None
    price_min: float | None = Field(None, description="Lowest ticket price in local currency; 0 if free")
    price_max: float | None = None
    is_free: bool | None = None
    categories: list[str] = Field(default_factory=list, description="e.g. music, outdoors, food, art, comedy, sports, family, nightlife, fitness, talks, markets")
    url: str | None = None
    description: str | None = Field(None, description="One or two sentences")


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
    categories: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list, description="Words likely to appear in matching event listings")


class RankedPick(BaseModel):
    id: str
    reason: str = Field(description="One short sentence on why it fits, mentioning timing if relevant")


class RerankResult(BaseModel):
    picks: list[RankedPick]


class Preferences(BaseModel):
    city: str | None = None
    region: str | None = None
    country: str | None = None
    timezone: str = "America/Los_Angeles"
    home_area: str | None = None
    interests: list[str] = Field(default_factory=list)
    travel_buffer_min: int = 30
