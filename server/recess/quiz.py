"""The onboarding quiz: defined once here, asked by Claude, the CLI and (later) the Chrome extension.

Recommendations wait until the quiz is done, because "what's good" depends on who's asking.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .models import Preferences

BUDGETS = {"Free only": 0.0, "Under $20": 20.0, "Under $50": 50.0, "Flexible": None}

QUESTIONS: list[dict] = [
    {"id": "city", "type": "text", "required": True,
     "question": "What city do you live in? Add a neighborhood if you like (e.g. 'Chicago, Logan Square')."},
    {"id": "timezone", "type": "text", "required": True,
     "question": "What's your timezone?",
     "hint": "IANA name, e.g. America/New_York, America/Chicago, America/Denver, America/Los_Angeles, Europe/London"},
    {"id": "interests", "type": "multi", "required": True,
     "question": "What do you like to do? Pick as many as you want.",
     "options": ["Live music", "Comedy", "Movies", "Theater & performance", "Restaurants & food", "Bars & nightlife",
                 "Coffee spots", "Fitness classes (pilates, yoga, spin)", "Playing sports", "Watching sports",
                 "Outdoors & hiking", "Museums & art", "Markets & pop-ups", "Shopping", "Crafts & making",
                 "Talks & learning", "Meetups & social", "Family-friendly"]},
    {"id": "hobbies", "type": "text", "required": False,
     "question": "Any hobbies we should know about? (e.g. golf, crochet, making coffee, running)"},
    {"id": "budget", "type": "single", "required": True,
     "question": "What do you usually like to spend on an outing?", "options": list(BUDGETS)},
    {"id": "deal_types", "type": "multi", "required": False,
     "question": "Which deals do you want to hear about?",
     "options": ["Food & drink deals", "Fitness intro offers", "Shopping sales", "Movie & ticket deals",
                 "Experiences (spa, classes)", "No deals"]},
    {"id": "vibe", "type": "multi", "required": False,
     "question": "What's your vibe?", "options": ["Low-key", "Lively", "Adventurous", "Cozy", "Active"]},
    {"id": "company", "type": "multi", "required": False,
     "question": "Who do you usually go with?", "options": ["Solo", "With a friend", "Groups", "Dates", "Family"]},
    {"id": "preferred_times", "type": "multi", "required": False,
     "question": "When are you usually up for things?",
     "options": ["Weekday mornings", "Weekday evenings", "Weekend mornings", "Weekend afternoons", "Weekend nights"]},
    {"id": "travel_range", "type": "single", "required": False,
     "question": "How far will you go?",
     "options": ["Walking distance", "My part of town", "Anywhere in the city", "Day trips too"]},
    {"id": "avoid", "type": "text", "required": False,
     "question": "Anything to avoid? (e.g. big crowds, alcohol-focused, a dietary need)"},
]

_BY_ID = {q["id"]: q for q in QUESTIONS}


class QuizError(ValueError):
    pass


def quiz_for_client() -> dict:
    return {
        "intro": "A quick quiz so Recess can suggest things you'll actually like. Takes about a minute.",
        "questions": QUESTIONS,
        "how_to_answer": "Send answers keyed by question id. Multi-choice answers are lists; options must match "
                         "the given text exactly. Free-text answers are strings. Optional questions can be skipped.",
    }


def apply_answers(prefs: Preferences, answers: dict) -> Preferences:
    """Validate quiz answers and turn them into the user's profile."""
    unknown = set(answers) - set(_BY_ID)
    if unknown:
        raise QuizError(f"Unknown question ids: {sorted(unknown)}")
    missing = [q["id"] for q in QUESTIONS if q["required"] and not answers.get(q["id"])]
    if missing:
        raise QuizError(f"Still need answers for: {missing}")

    clean: dict = {}
    for qid, value in answers.items():
        q = _BY_ID[qid]
        if value in (None, "", []):
            continue
        if q["type"] == "multi":
            values = [value] if isinstance(value, str) else list(value)
            bad = [v for v in values if v not in q["options"]]
            if bad:
                raise QuizError(f"{qid}: {bad} aren't options. Choose from {q['options']}")
            clean[qid] = values
        elif q["type"] == "single":
            if value not in q["options"]:
                raise QuizError(f"{qid}: '{value}' isn't an option. Choose from {q['options']}")
            clean[qid] = value
        else:
            clean[qid] = str(value).strip()

    city, _, area = clean["city"].partition(",")
    try:
        ZoneInfo(clean["timezone"])
    except Exception as exc:
        raise QuizError(f"timezone: '{clean['timezone']}' isn't a valid IANA timezone name") from exc

    deals = [d for d in clean.get("deal_types", []) if d != "No deals"]
    return prefs.model_copy(update={
        "city": city.strip(),
        "home_area": area.strip() or prefs.home_area,
        "timezone": clean["timezone"],
        "interests": clean["interests"],
        "hobbies": [h.strip() for h in clean.get("hobbies", "").split(",") if h.strip()],
        "budget_max": BUDGETS[clean["budget"]],
        "deal_types": deals,
        "vibe": clean.get("vibe", []),
        "company": clean.get("company", []),
        "preferred_times": clean.get("preferred_times", []),
        "travel_range": clean.get("travel_range"),
        "avoid": clean.get("avoid"),
        "quiz_completed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
