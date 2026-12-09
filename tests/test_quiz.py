import pytest

from recess.models import Preferences
from recess.quiz import QUESTIONS, QuizError, apply_answers

GOOD = {
    "city": "Chicago, Logan Square",
    "timezone": "America/Chicago",
    "interests": ["Live music", "Fitness classes (pilates, yoga, spin)"],
    "hobbies": "golf, crochet",
    "budget": "Under $20",
    "deal_types": ["Food & drink deals"],
    "preferred_times": ["Weekend afternoons"],
}


def test_answers_become_a_profile():
    p = apply_answers(Preferences(), GOOD)
    assert (p.city, p.home_area, p.timezone) == ("Chicago", "Logan Square", "America/Chicago")
    assert p.hobbies == ["golf", "crochet"] and p.budget_max == 20
    assert p.quiz_completed_at
    assert "Food & drink deals" in p.profile() and "golf" in p.profile()


def test_no_deals_means_no_deals():
    p = apply_answers(Preferences(), {**GOOD, "deal_types": ["No deals"]})
    assert p.deal_types == []


@pytest.mark.parametrize("bad, message", [
    ({"interests": ["Skydiving"]}, "aren't options"),
    ({"budget": "$1000"}, "isn't an option"),
    ({"timezone": "Chicago time"}, "timezone"),
    ({"favorite_color": "blue"}, "Unknown question"),
    ({"city": ""}, "Still need answers"),
])
def test_bad_answers_get_a_clear_message(bad, message):
    with pytest.raises(QuizError, match=message):
        apply_answers(Preferences(), {**GOOD, **bad})


def test_every_choice_question_has_options():
    assert all(q.get("options") for q in QUESTIONS if q["type"] != "text")
