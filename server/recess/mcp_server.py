"""Recess MCP server: tools (actions), resources (data Claude can read), prompts (templates)."""

from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from .service import Recess

INSTRUCTIONS = (
    "Recess: find it, fit it, bring a friend. It finds things to do from the user's event emails, pages "
    "they saved and the web, fits them around their Google Calendar, and books them with a friend. "
    "Use find_events for any 'what should I do / find me something' request and pass the user's words "
    "as the request. Before add_to_calendar with invites, confirm the event and the friend's email with "
    "the user. If find_events says the city is missing, ask for it and call set_preferences."
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


def create_server(recess: Recess) -> MCPServer:
    mcp = MCPServer("Recess", instructions=INSTRUCTIONS, version="0.1.0")

    # ---- tools ---------------------------------------------------------------
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=True))
    def find_events(request: str) -> dict:
        """Find things to do that match a request in plain words, e.g. 'something outdoorsy Saturday
        afternoon under $30'. Searches the user's event emails, saved pages and the web, skips anything
        that clashes with their calendar, and returns up to 5 picks with a reason for each."""
        return recess.find(request)

    @mcp.tool(annotations=READ_ONLY)
    def get_event(event_id: str) -> dict:
        """Full details of one event by id."""
        return recess.get_event(event_id) or {"error": f"No event with id {event_id}"}

    @mcp.tool(annotations=READ_ONLY)
    def check_availability(date_from: str, date_to: str) -> dict:
        """The user's busy blocks and free time between two dates (YYYY-MM-DD, inclusive)."""
        return recess.availability(date_from, date_to)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
    def add_to_calendar(event_id: str, invite_emails: list[str] | None = None) -> dict:
        """Add an event to the user's Google Calendar. Any invite_emails get a real Google Calendar
        invite by email. Confirm with the user before inviting anyone."""
        return recess.add_to_calendar(event_id, invite_emails)

    @mcp.tool(annotations=READ_ONLY)
    def find_contact(name: str) -> list[dict]:
        """Look up a friend's email address by name in the user's Google Contacts."""
        return recess.find_contact(name)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=True))
    def save_event_from_url(url: str) -> dict:
        """Save the event(s) on a web page (Luma, Eventbrite, Partiful, a venue site...) to the user's Recess."""
        return recess.save_url(url)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=True))
    def sync_now(days: int = 30) -> dict:
        """Import new event emails from the user's Gmail now (normally automatic)."""
        return recess.sync(days)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, idempotentHint=True, openWorldHint=False))
    def set_preferences(city: str | None = None, region: str | None = None, country: str | None = None,
                        timezone: str | None = None, home_area: str | None = None,
                        interests: list[str] | None = None, travel_buffer_min: int | None = None) -> dict:
        """Set the user's city (required before searching), timezone (IANA name, e.g. America/New_York),
        home neighborhood, interests, and the travel buffer in minutes kept around calendar events."""
        return recess.set_preferences(city=city, region=region, country=country, timezone=timezone,
                                      home_area=home_area, interests=interests,
                                      travel_buffer_min=travel_buffer_min)

    # ---- resources -------------------------------------------------------------
    @mcp.resource("recess://me/preferences", mime_type="application/json")
    def preferences() -> str:
        """The user's city, timezone, neighborhood, interests and travel buffer."""
        return recess.prefs.model_dump_json(indent=2)

    @mcp.resource("recess://me/sources", mime_type="application/json")
    def sources() -> str:
        """Which email senders have produced events, and how many."""
        return json.dumps(recess.store.sources(recess.user_id), indent=2)

    @mcp.resource("recess://me/stats", mime_type="application/json")
    def stats() -> str:
        """Event counts, last import time and the user's usage so far."""
        return json.dumps(recess.stats(), indent=2)

    @mcp.resource("recess://events/{event_id}", mime_type="application/json")
    def event(event_id: str) -> str:
        """One saved event."""
        ev = recess.store.get_event(recess.user_id, event_id)
        return json.dumps(ev.model_dump(exclude_none=True) if ev else {"error": "not found"})

    @mcp.resource("recess://me/free-time/{day}", mime_type="application/json")
    def free_time(day: str) -> str:
        """Busy blocks and free time on one day (YYYY-MM-DD)."""
        return json.dumps(recess.availability(day, day), indent=2)

    # ---- prompts ---------------------------------------------------------------
    @mcp.prompt(title="Find something to do")
    def find_something(vibe: str, when: str = "this weekend", budget: str = "any") -> str:
        """Find events matching a vibe, time and budget."""
        return (f"Find me something to do {when}. Vibe: {vibe}. Budget: {budget}. "
                "Use find_events, then show the top picks with time, price, place and why each fits my calendar.")

    @mcp.prompt(title="Plan with a friend")
    def plan_with_friend(friend: str, their_interests: str = "", when: str = "this weekend") -> str:
        """Find something you and a friend would both enjoy, then send them an invite."""
        return (f"I want to do something with {friend} {when}. They like: {their_interests or 'not sure'}. "
                "Use find_events with a request that blends my interests and theirs. Show the top 3. "
                f"When I pick one, look up {friend} with find_contact, confirm the email with me, "
                "then add_to_calendar with them invited.")

    @mcp.prompt(title="Fill my weekend")
    def fill_my_weekend() -> str:
        """A plan for the free gaps in your weekend."""
        return ("Look at my free time this weekend with check_availability, then use find_events to suggest "
                "one thing for each big free gap. Keep it to a short list I can say yes or no to.")

    return mcp
