"""Recess MCP server: tools (actions), resources (data Claude can read), prompts (templates)."""

from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from .service import Recess

INSTRUCTIONS = (
    "Recess: find it, fit it, bring a friend. It finds things to do (events, classes, showtimes, local "
    "deals) from the user's emails, pages they saved and the web, fits them around their Google Calendar, "
    "and books them with a friend. New users start with a short quiz: if find_events returns needs_quiz, "
    "ask the questions conversationally, a few at a time, offering the listed options, then call "
    "save_quiz_answers. Use find_events for any 'what should I do / find me something' request and pass "
    "the user's words as the request. Before add_to_calendar with invites, confirm the item and the "
    "friend's email with the user."
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


def create_server(recess: Recess) -> MCPServer:
    mcp = MCPServer("Recess", instructions=INSTRUCTIONS, version="0.1.0")

    # ---- tools ---------------------------------------------------------------
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=True))
    def find_events(request: str) -> dict:
        """Find things to do that match a request in plain words: events, classes, movie times and local
        deals, e.g. 'something outdoorsy Saturday afternoon under $30', 'a pilates class tomorrow',
        'any food deals this weekend', or just 'something fun'. Searches the user's emails, saved pages
        and the web, uses their quiz profile, skips anything that clashes with their calendar, and returns
        up to 5 picks with a reason for each. Returns needs_quiz for users who haven't done the quiz."""
        return recess.find(request)

    @mcp.tool(annotations=READ_ONLY)
    def get_quiz() -> dict:
        """The onboarding quiz (interests, hobbies, budget, deals, vibe, timing) and whether it's done."""
        return recess.quiz()

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, idempotentHint=True, openWorldHint=False))
    def save_quiz_answers(answers: dict) -> dict:
        """Save the user's quiz answers, keyed by question id (see get_quiz). Multi-choice answers are
        lists of the exact option text. Returns an error message naming any answer to fix."""
        from .quiz import QuizError
        try:
            return recess.save_quiz(answers)
        except QuizError as exc:
            return {"saved": False, "error": str(exc)}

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
    def set_preferences(region: str | None = None, country: str | None = None, home_area: str | None = None,
                        travel_buffer_min: int | None = None) -> dict:
        """Fine-tune settings the quiz doesn't ask: region/state, 2-letter country code (helps web search),
        home neighborhood, and the travel buffer in minutes kept around calendar events. To change
        interests, budget or other quiz answers, redo the quiz with save_quiz_answers."""
        return recess.set_preferences(region=region, country=country, home_area=home_area,
                                      travel_buffer_min=travel_buffer_min)

    # ---- resources -------------------------------------------------------------
    @mcp.resource("recess://me/preferences", mime_type="application/json")
    def preferences() -> str:
        """The user's profile from the quiz: city, interests, hobbies, budget, deals, vibe, timing."""
        return recess.prefs.model_dump_json(indent=2)

    @mcp.resource("recess://quiz", mime_type="application/json")
    def quiz() -> str:
        """The onboarding quiz questions and options."""
        return json.dumps(recess.quiz(), indent=2)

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
    @mcp.prompt(title="Get started")
    def get_started() -> str:
        """Take the quick quiz, then get your first suggestions."""
        return ("Help me get started with Recess. Call get_quiz and ask me the questions conversationally, a "
                "few at a time, showing the options. Then save my answers with save_quiz_answers, and use "
                "find_events to suggest 3 things for this weekend that fit my calendar.")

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
