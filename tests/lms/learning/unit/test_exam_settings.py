"""Exam settings: passage sanitizing, validation, shuffle stability, back-lock."""

from datetime import UTC, datetime, timedelta
from typing import Any

from app.modules.lms.domain.exam_render import question_context
from app.modules.lms.domain.learning.exam import (
    ModuleRun,
    merge_answers,
    variant_of,
)
from app.modules.lms.domain.step_content import ExamBlock, Question
from app.modules.lms.domain.translations import is_html_field

import pytest
from pydantic import ValidationError

NOW = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)


def _question(qid: str) -> dict[str, Any]:
    return {
        "id": qid,
        "type": "single",
        "prompt": qid,
        "options": [
            {"id": "a", "text": "A", "correct": True},
            {"id": "b", "text": "B"},
            {"id": "c", "text": "C"},
            {"id": "d", "text": "D"},
        ],
    }


def _exam(**settings: Any) -> ExamBlock:  # noqa: ANN401
    qids = [f"q{i}" for i in range(1, 9)]
    return ExamBlock.model_validate(
        {
            "id": "e",
            "kind": "custom",
            "sections": [
                {
                    "id": "s",
                    "modules": [
                        {
                            "id": "m",
                            "time_limit_sec": 600,
                            "questions": [_question(q) for q in qids],
                        }
                    ],
                }
            ],
            **settings,
        }
    )


def _run(at: datetime = NOW) -> ModuleRun:
    return ModuleRun("s", "m", at, at + timedelta(minutes=10), {})


def test_passage_is_sanitized_and_optional() -> None:
    question = Question.model_validate(
        {
            "id": "q",
            "type": "free",
            "prompt": "p",
            "passage": '<p onclick="x()">A <strong>b</strong></p><script>c</script>',
        }
    )
    assert "<script" not in question.passage and "onclick" not in question.passage
    assert question.passage == "<p>A <strong>b</strong></p>"
    assert Question(id="q", type="free", prompt="p").passage == ""
    assert Question(id="q", type="free", prompt="p", passage="  ").passage == ""


def test_template_context_sanitizes_passage_html() -> None:
    context = question_context(
        kind="custom",
        title="t",
        section={"id": "s"},
        module={"id": "m"},
        question={"id": "q", "type": "free", "prompt": "p"},
        index=1,
        total=1,
        params={},
        device="desktop",
        passage='<p>Hi</p><img src=x onerror="alert(1)"><script>x</script>',
    )
    html = str(context["question"]["passage_html"])
    assert "<p>Hi</p>" in html
    assert "onerror" not in html and "<script" not in html
    empty = question_context(
        kind="custom",
        title="t",
        section={},
        module={},
        question={"id": "q", "type": "free", "prompt": "p"},
        index=1,
        total=1,
        params={},
        device="desktop",
    )
    assert str(empty["question"]["passage_html"]) == ""


def test_passage_is_a_translatable_html_field() -> None:
    assert is_html_field("b:e/q:q1/passage") and is_html_field("b:t/html")
    assert not is_html_field("b:e/q:q1/prompt")


def test_settings_defaults_keep_old_data_and_validate() -> None:
    block = _exam()
    assert (block.break_sec, block.allow_back, block.results) == (0, True, "full")
    assert not block.shuffle_questions and not block.shuffle_options
    assert block.max_attempts == 1
    assert _exam(calculator="desmos").calculator == "desmos"
    for bad in (
        {"break_sec": -1},
        {"break_sec": 3601},
        {"max_attempts": 0},
        {"max_attempts": 11},
        {"results": "all"},
        {"calculator": "abacus"},
    ):
        with pytest.raises(ValidationError):
            _exam(**bad)


def test_shuffle_is_stable_per_run_and_differs_between_runs() -> None:
    block = _exam(shuffle_questions=True, shuffle_options=True)
    module = block.sections[0].modules[0]
    run = _run()
    first = variant_of(module, block, run)
    assert first == variant_of(module, block, _run())
    assert sorted(first.question_ids) == sorted(q.id for q in module.questions)
    assert set(first.option_order) == {q.id for q in module.questions}
    others = {
        variant_of(module, block, _run(NOW + timedelta(seconds=s))).question_ids
        for s in range(1, 6)
    }
    assert len(others | {first.question_ids}) > 1
    plain = variant_of(module, _exam(), run)
    assert plain.question_ids == tuple(q.id for q in module.questions)
    assert plain.option_order == {}


def test_back_lock_refuses_changing_an_earlier_question() -> None:
    block = _exam(allow_back=False)
    module = block.sections[0].modules[0]
    run = _run()
    assert merge_answers(block, module, run, {"q1": {"option_ids": ["a"]}})
    assert merge_answers(block, module, run, {"q3": {"option_ids": ["b"]}})
    assert run.reached == 2
    assert merge_answers(block, module, run, {"q1": {"option_ids": ["a"]}})
    assert not merge_answers(block, module, run, {"q1": {"option_ids": ["b"]}})
    assert not merge_answers(block, module, run, {"q2": {"option_ids": ["a"]}})
    assert run.answers["q1"] == {"option_ids": ["a"]} and "q2" not in run.answers
    free = _exam()
    other = _run()
    assert merge_answers(free, module, other, {"q3": {"option_ids": ["a"]}})
    assert merge_answers(free, module, other, {"q1": {"option_ids": ["b"]}})
