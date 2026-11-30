"""Badge rules read as sentences in uz, ru and en (the course landing page)."""

from uuid import UUID

from app.modules.lms.domain.badges import BadgeEvent, describe_rule, parse_rule

import pytest

STEP = UUID("0190a0a0-0000-7000-8000-000000000001")
SECTIONS = {"intro": "Basics"}
STEPS = {STEP: "Fractions"}


def text(rule: dict[str, object], locale: str = "en") -> str:
    return describe_rule(parse_rule(rule), locale, SECTIONS, STEPS)


@pytest.mark.parametrize("event", list(BadgeEvent))
@pytest.mark.parametrize("locale", ["uz", "ru", "en"])
def test_every_event_reads_with_and_without_a_count(
    event: BadgeEvent, locale: str
) -> None:
    """Each event has a phrase in each locale, with the count folded in."""
    plain = text({"event": event.value, "condition": None}, locale)
    counted = text(
        {"event": event.value, "condition": {"op": "count_gte", "value": 5}}, locale
    )
    assert plain and "{" not in plain
    assert "{" not in counted
    if event is not BadgeEvent.COURSE_COMPLETED:
        assert "5" in counted


def test_leaves() -> None:
    """Score, section, step and the enrolment window."""
    assert text({"event": "step_completed", "condition": None}) == "Complete a lesson"
    assert (
        text({"event": "test_passed", "condition": {"op": "score_gte", "value": 80}})
        == "Pass a test with a score of at least 80%"
    )
    assert (
        text(
            {
                "event": "section_completed",
                "condition": {"op": "section_is", "section_id": "intro"},
            }
        )
        == "Complete a section in the section «Basics»"
    )
    assert (
        text(
            {
                "event": "step_completed",
                "condition": {"op": "step_is", "step_id": str(STEP)},
            }
        )
        == "Complete a lesson in the lesson «Fractions»"
    )
    assert (
        text(
            {
                "event": "course_completed",
                "condition": {"op": "within_days_of_enroll", "value": 30},
            }
        )
        == "Complete the course within 30 days of enrolling"
    )


def test_unknown_ids_read_as_chosen() -> None:
    """An id missing from the titles (hidden or removed) is not leaked."""
    rule = {
        "event": "step_completed",
        "condition": {"op": "section_is", "section_id": "gone"},
    }
    assert text(rule, "ru") == "Пройти урок в выбранном разделе"
    other = {
        "event": "step_completed",
        "condition": {"op": "step_is", "step_id": str(UUID(int=255))},
    }
    assert text(other, "uz") == "Darsni yakunlash tanlangan darsda"


def test_groups_count_and_not() -> None:
    """A top-level count folds into the event; nested groups get parentheses."""
    rule = {
        "event": "test_passed",
        "condition": {
            "op": "and",
            "children": [
                {"op": "count_gte", "value": 3},
                {"op": "score_gte", "value": 90},
            ],
        },
    }
    assert text(rule) == "Pass 3 tests with a score of at least 90%"
    assert text(rule, "ru") == "Сдать 3 теста с результатом не ниже 90%"
    assert text(rule, "uz") == "3 ta testdan oʻtish kamida 90% natija bilan"
    nested = {
        "event": "exam_scored",
        "condition": {
            "op": "or",
            "children": [
                {"op": "not", "child": {"op": "section_is", "section_id": "intro"}},
                {
                    "op": "and",
                    "children": [
                        {"op": "score_gte", "value": 70},
                        {"op": "within_days_of_enroll", "value": 7},
                    ],
                },
            ],
        },
    }
    assert text(nested) == (
        "Take an exam not in the section «Basics» or "
        "(with a score of at least 70% and within 7 days of enrolling)"
    )
    assert (
        text(
            {"event": "reviews_done", "condition": {"op": "count_gte", "value": 21}},
            "ru",
        )
        == "Повторить 21 карточку за день"
    )
    counted_inside = {
        "event": "streak_reached",
        "condition": {
            "op": "or",
            "children": [
                {"op": "count_gte", "value": 2},
                {"op": "score_gte", "value": 50},
            ],
        },
    }
    assert text(counted_inside) == (
        "Keep a learning streak at least 2 times or with a score of at least 50%"
    )


def test_unknown_locale_falls_back_to_english() -> None:
    """Locales outside uz, ru and en read in English."""
    assert describe_rule(parse_rule({"event": "course_completed"}), "de") == (
        "Complete the course"
    )
