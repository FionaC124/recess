# Recess

**Find it, fit it, bring a friend.**

Recess finds things to do (events, classes, movie times and local deals) across your emails, pages you
save and the web; fits them around your Google Calendar; and sends a real calendar invite to a friend.
It starts with a one-minute quiz about your interests, so suggestions fit you. It's an MCP server, so you
can use it from Claude, with a Chrome extension coming next.

> "Something outdoorsy Saturday afternoon under $30" → Recess sees you're at brunch 10–12, skips the 10:30
> bird walk, and suggests the 2pm garden tour from a newsletter you never opened: *"2–4pm, fits after brunch, $10."*
> "Invite Maya" → Maya gets a Google Calendar invite.
>
> "Any food deals this weekend?" → *"Chipotle BOGO burritos, Fri–Sun. You're free Saturday from 12:30."*

## Why I built it
Event newsletters pile up in my inbox. When I actually want something to do, I can't find it in them, so I
end up searching the web from scratch and then checking my calendar by hand.

## How it works

```
Gmail (Promotions + event platforms) ─┐
Pages you save (Chrome extension)     ├─► Claude extracts events ─► your index (SQLite + full-text search)
Web search (Claude web_search)        ┘                                   │
                                                                          ▼
"something outdoorsy Sat afternoon" ─► parse ─► calendar ─► retrieve ─► web ─► filters ─► rerank ─► top 5 + why
                                                                                                     │
                                                                Add to Google Calendar + invite a friend
```

- **Quiz first:** city, interests, hobbies, budget, which deals you want, vibe, best times. Defined once in
  `quiz.py` and asked the same way by Claude, the command line and the extension. No recommendations until it's done.
- **Not just events:** every item has a kind: `event`, `class` (each session), `showing` (movie times),
  `deal` (valid Fri–Sun, no fixed time, so Recess suggests when to go), or `activity` (exhibits, pop-ups).
- **No setup inbox import:** reads the Promotions tab plus emails from event platforms (Luma, Eventbrite,
  Partiful, DICE...). A quick Claude check keeps things to do and the deal types you picked, and drops the
  rest (receipts, retail sales you didn't ask for). Only the items are stored, never emails.
- **Works in any city:** your city and timezone are settings.
- **Calendar-aware:** busy blocks (plus a travel buffer) remove clashing events; results say how they fit.
- **One search path:** Claude, the extension and the evals all call the same `find_events` pipeline.

### MCP server
| Primitive | What Recess exposes |
|---|---|
| **Tools** | `find_events`, `get_quiz`, `save_quiz_answers`, `get_event`, `check_availability`, `add_to_calendar` (with invites), `find_contact`, `save_event_from_url`, `sync_now`, `set_preferences` |
| **Resources** | `recess://me/preferences`, `recess://quiz`, `recess://me/sources`, `recess://me/stats`, `recess://events/{event_id}`, `recess://me/free-time/{day}` |
| **Prompts** | `get_started` (runs the quiz), `find_something`, `plan_with_friend`, `fill_my_weekend` |

## Run it locally

**1. Install** (Python 3.11+)
```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
```

**2. Google Cloud (one time, about 10 minutes)**
1. Create a project at console.cloud.google.com.
2. Enable the **Gmail API**, **Google Calendar API** and **People API**.
3. OAuth consent screen: External, add yourself as a test user.
4. Credentials → Create OAuth client ID → **Desktop app** → download the JSON to `~/.recess/credentials.json`.

**3. Claude API access**
```bash
ant auth login   # or set ANTHROPIC_API_KEY
```

**4. Sign in, take the quiz, import**
```bash
.venv/bin/recess auth
.venv/bin/recess quiz --region IL --country US
.venv/bin/recess sync
.venv/bin/recess find "something outdoorsy Saturday afternoon under \$30"
.venv/bin/recess find "any food deals this weekend"
```

**5. Use it from Claude Code**
```bash
claude mcp add recess -- "$(pwd)/.venv/bin/recess" serve
```
For Claude Desktop, add to `claude_desktop_config.json`:
```json
{"mcpServers": {"recess": {"command": "/absolute/path/to/recess/.venv/bin/recess", "args": ["serve"]}}}
```

Settings (environment variables): `RECESS_HOME` (default `~/.recess`), `RECESS_MODEL` (default `claude-opus-5-5`), `RECESS_USER`.

## Evals
See [evals/README.md](evals/README.md). Each pipeline step is scored on 20 real cases (hit@3 and constraint violations) against a frozen snapshot.

## Tests
```bash
.venv/bin/pytest
```
Tests use a fake Claude and a fake calendar, so they run offline.

## Roadmap
- [x] Week 1: inbox import, extraction, index, calendar fit, web search, invites, MCP server (local), tests, eval harness
- [x] Onboarding quiz; deals, classes, showtimes and activities alongside events
- [ ] Week 2: hosted server (Fly.io), Google sign-in for the claude.ai connector, background sync
- [ ] Week 3: Chrome extension (search side panel, "Save to Recess", book + invite), first 3–5 users
- [ ] Week 4: 20-case eval, fixes, demo video, write-up

## License
MIT, see [LICENSE](LICENSE).
