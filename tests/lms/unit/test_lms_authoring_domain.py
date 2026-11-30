"""Embed providers, runtime profiles, translations and the video completion rule."""

from typing import get_args

from app.modules.lms.domain.embed_providers import (
    EmbedUrlError,
    approved_frame_origins,
    normalize_embed,
)
from app.modules.lms.domain.runtimes import ISOLATED_RUNTIMES, RUNTIMES
from app.modules.lms.domain.step_content import (
    CodeBlock,
    HtmlBlock,
    InteractiveVideoBlock,
    StepContent,
    video_complete,
)
from app.modules.lms.domain.student_render import render_step
from app.modules.lms.domain.translations import (
    TranslationVariant,
    apply_translation,
    extract_fields,
    source_hash,
    translation_status,
)
from app.shared.contracts.lms_blocks import CodeRuntime

import pytest
from pydantic import ValidationError

SCRATCH = "https://scratch.mit.edu/projects/123456"


@pytest.mark.parametrize(
    "url",
    [
        SCRATCH,
        f"{SCRATCH}/",
        f"{SCRATCH}/editor/",
        f"{SCRATCH}/embed",
        "http://scratch.mit.edu/projects/123456/fullscreen",
    ],
)
def test_scratch_urls_normalize_to_the_embed_player(url: str) -> None:
    embed = normalize_embed(url)
    assert embed.embed_url == f"{SCRATCH}/embed"
    assert embed.open_url == f"{SCRATCH}/editor/"
    assert embed.frame_origin == "https://scratch.mit.edu"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ",
        ),
        (
            "https://youtu.be/dQw4w9WgXcQ",
            "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ",
        ),
        ("https://vimeo.com/76979871", "https://player.vimeo.com/video/76979871"),
        (
            "https://www.geogebra.org/m/abcd1234",
            "https://www.geogebra.org/material/iframe/id/abcd1234",
        ),
        (
            "https://www.desmos.com/calculator/abcd1234",
            "https://www.desmos.com/calculator/abcd1234?embed",
        ),
    ],
)
def test_other_providers(url: str, expected: str) -> None:
    embed = normalize_embed(url)
    assert embed.embed_url == expected
    assert embed.frame_origin in approved_frame_origins()


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/projects/1",
        "https://scratch.mit.edu/users/x",
        "https://user:pw@scratch.mit.edu/projects/1",
        "https://scratch.mit.edu:8443/projects/1",
        "javascript:alert(1)",
        "",
    ],
)
def test_rejected_embeds(url: str) -> None:
    with pytest.raises(EmbedUrlError):
        normalize_embed(url)


def test_html_embed_block_stores_normalized_url_and_renders_links() -> None:
    block = HtmlBlock(id="h", source="embed", embed_url=f"{SCRATCH}/editor")
    assert block.embed_url == f"{SCRATCH}/embed"
    rendered = render_step(StepContent(title="t", blocks=[block]), revision_id="r")
    html = rendered["blocks"][0]
    assert html["open_url"] == f"{SCRATCH}/editor/"
    assert html["frame_origin"] == "https://scratch.mit.edu"


def test_html_allowed_sources_limited_to_registry() -> None:
    assert HtmlBlock(allowed_sources=["https://www.desmos.com/"]).allowed_sources == [
        "https://www.desmos.com"
    ]
    with pytest.raises(ValidationError):
        HtmlBlock(allowed_sources=["https://evil.example"])


def test_registry_covers_every_runtime_id() -> None:
    assert set(RUNTIMES) == set(get_args(CodeRuntime))
    assert ISOLATED_RUNTIMES == {"c", "cpp", "python", "javascript", "sql"}
    for profile in RUNTIMES.values():
        assert set(profile.labels) == {"uz", "ru", "en"}
        assert profile.default_time_limit_ms <= profile.max_time_limit_ms


def test_code_block_runtime_rules() -> None:
    validate = CodeBlock(runtime="validate")
    assert validate.validate_format == "json"
    assert validate.memory_mb == RUNTIMES["validate"].default_memory_mb
    assert CodeBlock(runtime="web").web_files is not None
    assert CodeBlock(runtime="python", validate_format="yaml").validate_format is None
    with pytest.raises(ValidationError):
        CodeBlock(runtime="r", grading="isolated")
    with pytest.raises(ValidationError):
        CodeBlock(runtime="validate", time_limit_ms=60_000)


def test_isolated_grading_hides_hidden_tests_from_learners() -> None:
    tests = [{"id": "a", "name": "v"}, {"id": "b", "name": "h", "hidden": True}]
    for grading, ids in (("isolated", ["a"]), ("browser", ["a", "b"])):
        block = CodeBlock(id="c", runtime="c", grading=grading, tests=tests)
        rendered = render_step(StepContent(title="t", blocks=[block]), revision_id="r")
        assert [t["id"] for t in rendered["blocks"][0]["tests"]] == ids


def _video() -> InteractiveVideoBlock:
    return InteractiveVideoBlock(
        id="v",
        url="https://x.test/v.mp4",
        interactions=[
            {
                "id": "q1",
                "at_sec": 1,
                "text": "Q1",
                "options": [{"id": "o1", "text": "A", "feedback": "nice"}],
            },
            {"id": "q2", "at_sec": 2, "text": "Q2", "required": False},
            {"id": "n", "at_sec": 3, "kind": "note", "text": "note"},
        ],
    )


def test_video_completes_when_required_questions_are_answered() -> None:
    block = _video()
    assert not video_complete(block, set())
    assert video_complete(block, {"q1"})
    assert video_complete(InteractiveVideoBlock(url="https://x.test/v"), set())


def test_translation_paths_are_id_based_and_track_staleness() -> None:
    content = StepContent(title="Lesson", blocks=[_video()])
    fields = extract_fields(content)
    assert fields["b:v/i:q1/o:o1/feedback"] == "nice"
    assert "b:v/i:n/text" in fields
    variants = {
        "title": TranslationVariant("Dars", source_hash("Lesson")),
        "b:v/i:q1/text": TranslationVariant("S1", source_hash("old")),
    }
    status = translation_status(content, variants)
    assert status["title"] == "current"
    assert status["b:v/i:q1/text"] == "stale"
    assert status["b:v/i:q2/text"] == "missing"
    translated = apply_translation(content, "uz", {"uz": variants})
    assert translated.title == "Dars"
    video = translated.blocks[0]
    assert isinstance(video, InteractiveVideoBlock)
    assert video.interactions[0].text == "S1"
    assert video.interactions[1].text == "Q2"
    assert content.title == "Lesson"
    reordered = content.model_copy(deep=True)
    reordered_video = reordered.blocks[0]
    assert isinstance(reordered_video, InteractiveVideoBlock)
    reordered_video.interactions.reverse()
    assert extract_fields(reordered).keys() == fields.keys()
