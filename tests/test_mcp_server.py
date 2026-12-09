import json

import anyio
from mcp import Client

from conftest import FakeLLM, make_recess
from recess.mcp_server import create_server
from recess.models import Event, ParsedRequest


def test_server_exposes_all_three_primitives_and_find_works(store, settings):
    eid = store.upsert_event("u1", Event(title="Lantern Walk", start_date="2026-12-12", start_time="18:00"), "email", None)
    llm = FakeLLM(parsed=ParsedRequest(date_from="2026-12-12", date_to="2026-12-12", keywords=["lantern"]))
    app = make_recess(store, settings, llm)
    app.calendar = lambda: (_ for _ in ()).throw(RuntimeError("no google in tests"))
    server = create_server(app)

    async def run():
        async with Client(server) as c:
            tools = {t.name for t in (await c.list_tools()).tools}
            resources = {str(r.uri) for r in (await c.list_resources()).resources}
            templates = {t.uri_template for t in (await c.list_resource_templates()).resource_templates}
            prompts = {p.name for p in (await c.list_prompts()).prompts}
            found = await c.call_tool("find_events", {"request": "lantern walk saturday"})
            ev = await c.read_resource(f"recess://events/{eid}")
            prompt = await c.get_prompt("plan_with_friend", {"friend": "Maya"})
            return tools, resources, templates, prompts, found, ev, prompt

    tools, resources, templates, prompts, found, ev, prompt = anyio.run(run)
    assert tools == {"find_events", "get_quiz", "save_quiz_answers", "get_event", "check_availability",
                     "add_to_calendar", "find_contact", "save_event_from_url", "sync_now", "set_preferences"}
    assert resources == {"recess://me/preferences", "recess://quiz", "recess://me/sources", "recess://me/stats"}
    assert templates == {"recess://events/{event_id}", "recess://me/free-time/{day}"}
    assert prompts == {"get_started", "find_something", "plan_with_friend", "fill_my_weekend"}
    payload = found.structured_content or json.loads(found.content[0].text)
    assert payload["results"][0]["title"] == "Lantern Walk"
    assert json.loads(ev.contents[0].text)["title"] == "Lantern Walk"
    assert "Maya" in prompt.messages[0].content.text
