"""Whole-block variants: structure check and grading overlay from the source."""

from typing import Any

from app.modules.lms.domain.block_variants import (
    VariantMismatchError,
    block_hash,
    overlay_grading,
    parse_block,
)
from app.modules.lms.domain.step_content import (
    InteractiveVideoBlock,
    TestBlock,
    VideoBlock,
)

import pytest


def _quiz() -> dict[str, Any]:
    return {
        "id": "quiz",
        "type": "test",
        "config": {"max_attempts": 2},
        "questions": [
            {
                "id": "q1",
                "type": "single",
                "prompt": "Which one?",
                "points": 2,
                "explanation": "Because.",
                "options": [
                    {"id": "a", "text": "Alpha", "correct": True},
                    {"id": "b", "text": "Beta"},
                ],
            },
            {
                "id": "q2",
                "type": "text",
                "prompt": "Name it.",
                "answer": {"accepted": ["limit"]},
            },
        ],
    }


def _variant_quiz() -> dict[str, Any]:
    data = _quiz()
    data["config"] = {"max_attempts": 9}
    q1, q2 = data["questions"]
    q1.update(prompt="Какой?", points=50, explanation="Потому что.")
    q1["options"] = [
        {"id": "b", "text": "Бета", "correct": True},
        {"id": "a", "text": "Альфа", "correct": False},
    ]
    q2.update(prompt="Назовите.", answer={"accepted": ["предел"]})
    return data


def test_overlay_keeps_variant_texts_and_source_grading() -> None:
    source = parse_block(_quiz())
    result = overlay_grading(source, parse_block(_variant_quiz()))

    assert isinstance(result, TestBlock) and isinstance(source, TestBlock)
    q1, q2 = result.questions
    assert q1.prompt == "Какой?" and q1.explanation == "Потому что."
    assert q2.prompt == "Назовите."
    # Grading: points, answer keys, correct flags and config are the source's.
    assert q1.points == 2
    assert q2.answer is not None and q2.answer.accepted == ["limit"]
    assert q1.options is not None
    assert [(o.id, o.text, o.correct) for o in q1.options] == [
        ("a", "Альфа", True),
        ("b", "Бета", False),
    ]
    assert result.config == source.config


def test_overlay_takes_media_and_files_from_the_source() -> None:
    source = VideoBlock.model_validate(
        {"id": "v", "url": "https://youtu.be/abc", "caption": "Intro"}
    )
    variant = VideoBlock.model_validate(
        {"id": "v", "url": "https://evil.test/x.mp4", "caption": "Введение"}
    )

    result = overlay_grading(source, variant)

    assert isinstance(result, VideoBlock)
    assert result.url == "https://youtu.be/abc"
    assert result.file_id == source.file_id and result.source == source.source
    assert result.caption == "Введение"


def test_interactive_video_keeps_checkpoint_answers() -> None:
    def video(text: str, correct: str) -> InteractiveVideoBlock:
        return InteractiveVideoBlock.model_validate(
            {
                "id": "iv",
                "url": "https://youtu.be/abc",
                "interactions": [
                    {
                        "id": "i1",
                        "at_sec": 10,
                        "text": text,
                        "options": [
                            {"id": "a", "text": f"{text} a", "correct": correct == "a"},
                            {"id": "b", "text": f"{text} b", "correct": correct == "b"},
                        ],
                    }
                ],
            }
        )

    result = overlay_grading(video("Which?", "a"), video("Какой?", "b"))

    assert isinstance(result, InteractiveVideoBlock)
    item = result.interactions[0]
    assert item.text == "Какой?" and item.at_sec == 10
    assert [(o.text, o.correct) for o in item.options] == [
        ("Какой? a", True),
        ("Какой? b", False),
    ]


def test_another_block_type_is_rejected() -> None:
    source = parse_block(_quiz())
    variant = parse_block({"id": "quiz", "type": "text", "html": "<p>x</p>"})

    with pytest.raises(VariantMismatchError) as error:
        overlay_grading(source, variant)

    assert error.value.reason == "type"


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["questions"][0]["options"][0].update(id="z"),
        lambda d: d["questions"][1].update(id="q3"),
        lambda d: d["questions"].pop(),
        lambda d: d["questions"][0]["options"].append({"id": "c", "text": "Extra"}),
    ],
    ids=["option-id", "question-id", "missing-question", "extra-option"],
)
def test_nested_id_mismatch_is_rejected(change: Any) -> None:  # noqa: ANN401
    data = _variant_quiz()
    change(data)

    with pytest.raises(VariantMismatchError) as error:
        overlay_grading(parse_block(_quiz()), parse_block(data))

    assert error.value.reason == "ids"


def test_block_hash_changes_with_the_source() -> None:
    first = parse_block(_quiz())
    edited = _quiz()
    edited["questions"][0]["prompt"] = "Which one now?"

    assert block_hash(first) == block_hash(parse_block(_quiz()))
    assert block_hash(first) != block_hash(parse_block(edited))
