"""The built-in SAT template renders the digital SAT layout and its tools."""

from typing import Any

from app.modules.lms.domain.exam_default_templates import builtin_template
from app.modules.lms.domain.exam_render import (
    compile_template,
    question_context,
    render_question,
)
from app.modules.lms.domain.exam_templates import ExamDevice

import pytest

PARAMS = {"show_desmos": True, "answer_style": "letters", "accent": "blue"}
QUESTION = {
    "id": "q1",
    "type": "single",
    "prompt": "Which choice completes the text?",
    "options": [{"id": "a", "text": "Alpha"}, {"id": "b", "text": "Beta"}],
}


def _render(device: ExamDevice, *, passage: str = "", lang: str = "en") -> str:
    template = builtin_template("sat", device)
    assert template is not None
    context: dict[str, Any] = question_context(
        kind="sat",
        title="Practice",
        section={"id": "s1", "title": "Reading and Writing"},
        module={"id": "m1", "title": "Module 1", "time_limit_sec": 1920},
        question=QUESTION,
        index=3,
        total=27,
        params=PARAMS,
        device=device,
        passage=passage,
        lang=lang,
    )
    return render_question(
        compile_template(template.source), context, parent_origin="http://lms.test"
    )


def test_desktop_has_split_question_bar_and_tools() -> None:
    html = _render("desktop", passage="<p>The quiet river flows.</p>")
    # two panes with a draggable divider
    assert "data-split" in html and "data-split-handle" in html
    assert 'role="separator"' in html and 'aria-orientation="vertical"' in html
    assert 'data-ann-target="passage"' in html and 'data-ann-target="prompt"' in html
    # the question bar: number, mark for review, report, the eliminator toggle
    assert '<span class="num">3</span>' in html
    assert "data-mark" in html and "Mark for Review" in html
    assert "data-report" in html and "Report a problem" in html
    # narrow panes swap to a short mark label and an icon-only report button
    assert '<span class="short">Mark</span>' in html
    assert 'aria-label="Report a problem"' in html
    assert "data-strike-mode" in html and "Module 1" in html
    # every option row can be crossed out and restored
    for option in ("a", "b"):
        assert f'data-choice="{option}"' in html
        assert f'data-strike="{option}"' in html and f'data-undo="{option}"' in html
    # the selection popover: three colours, underline, delete, note
    assert "data-ann-pop" in html
    for colour in ("yellow", "blue", "pink"):
        assert f'data-ann-color="{colour}"' in html
    for tool in ("data-ann-underline", "data-ann-delete", "data-ann-note-save"):
        assert tool in html
    # the bridge keeps the answer protocol and adds the tools messages
    for message in (
        "ihsp-exam-answer",
        "ihsp-exam-state",
        "ihsp-exam-tools",
        "ihsp-exam-report",
        "ihsp-exam-escape",
    ):
        assert message in html
    assert "correct" not in html.lower()


def test_desktop_without_passage_has_no_divider() -> None:
    html = _render("desktop")
    # the bridge script names the selector, so look for the element itself
    assert "data-split-handle>" not in html and 'role="separator"' not in html
    assert 'data-ann-target="passage"' not in html
    assert 'class="solo"' in html


def test_mobile_stacks_a_collapsible_passage() -> None:
    html = _render("mobile", passage="<p>The quiet river flows.</p>")
    assert '<details class="passage-box" open>' in html
    assert "data-split-handle>" not in html and 'role="separator"' not in html
    assert "data-mark" in html and "data-strike-mode" in html and "data-ann-pop" in html


@pytest.mark.parametrize(
    ("lang", "mark", "undo"),
    [
        ("ru", "Отметить для проверки", "Вернуть"),
        ("uz", "Tekshirish uchun belgilash", "Qaytarish"),
    ],
)
def test_labels_follow_the_language(lang: str, mark: str, undo: str) -> None:
    html = _render("desktop", passage="<p>Text</p>", lang=lang)
    assert mark in html and undo in html
