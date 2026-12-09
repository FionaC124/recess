"""The onboarding quiz: defined once here, asked by Claude, the CLI and (later) the Chrome extension.

Recommendations wait until the quiz is done, because "what's good" depends on who's asking.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .models import Preferences

BUDGETS = {"Free only": 0.0, "Under $20": 20.0, "Under $50": 50.0, "Flexible": None}

TIMEZONES = {
    "Pacific (Vancouver, Seattle, LA)": "America/Vancouver",
    "Mountain (Calgary, Denver)": "America/Edmonton",
    "Arizona (Phoenix)": "America/Phoenix",
    "Central (Chicago, Winnipeg, Dallas)": "America/Chicago",
    "Eastern (Toronto, New York, Miami)": "America/Toronto",
    "Atlantic (Halifax)": "America/Halifax",
    "Newfoundland (St. John's)": "America/St_Johns",
    "Alaska (Anchorage)": "America/Anchorage",
    "Hawaii (Honolulu)": "Pacific/Honolulu",
    "UK & Ireland (London, Dublin)": "Europe/London",
    "Central Europe (Paris, Berlin, Madrid)": "Europe/Paris",
}

# Words people type for a timezone, checked in order, so "pacific time, vancouver" works.
_TZ_WORDS = [
    ("newfoundland", "America/St_Johns"), ("atlantic", "America/Halifax"), ("halifax", "America/Halifax"),
    ("arizona", "America/Phoenix"), ("phoenix", "America/Phoenix"),
    ("alaska", "America/Anchorage"), ("hawaii", "Pacific/Honolulu"),
    ("pacific", "America/Vancouver"), ("vancouver", "America/Vancouver"), ("seattle", "America/Los_Angeles"),
    ("los angeles", "America/Los_Angeles"), ("san francisco", "America/Los_Angeles"), ("pst", "America/Los_Angeles"),
    ("pdt", "America/Los_Angeles"), ("mountain", "America/Edmonton"), ("calgary", "America/Edmonton"),
    ("edmonton", "America/Edmonton"), ("denver", "America/Denver"), ("mst", "America/Denver"),
    ("europe", "Europe/Paris"), ("paris", "Europe/Paris"), ("berlin", "Europe/Berlin"), ("madrid", "Europe/Madrid"),
    ("central", "America/Chicago"), ("chicago", "America/Chicago"), ("winnipeg", "America/Winnipeg"),
    ("cst", "America/Chicago"), ("eastern", "America/Toronto"), ("toronto", "America/Toronto"),
    ("new york", "America/New_York"), ("est", "America/New_York"), ("edt", "America/New_York"),
    ("london", "Europe/London"), ("dublin", "Europe/Dublin"), ("uk", "Europe/London"),
]

QUESTIONS: list[dict] = [
    {"id": "city", "type": "text", "required": True,
     "question": "What city do you live in? Add a neighborhood if you like (e.g. 'Chicago, Logan Square')."},
    {"id": "timezone", "type": "single", "required": True, "allow_other": True,
     "question": "What's your timezone?", "options": list(TIMEZONES),
     "hint": "Pick one, or type your own (e.g. 'Asia/Tokyo')"},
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
                         "the given text exactly. Free-text answers are strings. Questions with allow_other also "
                         "take the user's own words. Optional questions can be skipped.",
    }


def resolve_timezone(text: str) -> str:
    """An option label, an IANA name ('America/Vancouver') or plain words ('pacific time, vancouver')."""
    text = text.strip()
    if text in TIMEZONES:
        return TIMEZONES[text]
    if "/" in text:  # full names only: bare "EST"/"PST" are fixed offsets that ignore daylight saving
        try:
            ZoneInfo(text)
            return text
        except Exception:
            pass
    lowered = f" {text.lower()} "
    for word, tz in _TZ_WORDS:
        if f" {word} " in lowered.replace(",", " ").replace(".", " ").replace("(", " ").replace(")", " "):
            return tz
    raise QuizError(f"timezone: couldn't tell which timezone '{text}' is. Pick one of the options.")


def validate_answer(qid: str, value):
    """Check one answer and return it cleaned up. Raises QuizError with a message to show the user."""
    if qid not in _BY_ID:
        raise QuizError(f"Unknown question id: {qid}")
    q = _BY_ID[qid]
    if value in (None, "", []):
        if q["required"]:
            raise QuizError(f"{qid}: this one is required")
        return None
    if q["type"] == "multi":
        values = [value] if isinstance(value, str) else list(value)
        bad = [v for v in values if v not in q["options"]]
        if bad:
            raise QuizError(f"{qid}: {bad} aren't options. Choose from {q['options']}")
        return values
    if q["type"] == "single":
        if qid == "timezone":
            return resolve_timezone(str(value))
        if value not in q["options"]:
            raise QuizError(f"{qid}: '{value}' isn't an option. Choose from {q['options']}")
        return value
    return str(value).strip()


def apply_answers(prefs: Preferences, answers: dict) -> Preferences:
    """Validate quiz answers and turn them into the user's profile."""
    unknown = set(answers) - set(_BY_ID)
    if unknown:
        raise QuizError(f"Unknown question ids: {sorted(unknown)}")
    missing = [q["id"] for q in QUESTIONS if q["required"] and not answers.get(q["id"])]
    if missing:
        raise QuizError(f"Still need answers for: {missing}")
    clean = {qid: v for qid, value in answers.items()
             if (v := validate_answer(qid, value)) is not None}

    city, _, area = clean["city"].partition(",")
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
