"""Whole-block translation variants: structure check and grading overlay.

A variant is a full copy of one source block in another language. The author may
rewrite every text, but the structure is the source's: the same block type and
the same ids of questions, options, pairs, blanks, cards, interactions, tests,
sections and modules. Answer keys, grading settings, media and file references
always come from the source block, so a variant can never change how a step is
graded or which files it shows; children follow the source order.
"""

import hashlib
import json
from collections.abc import Callable, Iterator, Sequence
from typing import Any, TypeVar

from app.modules.lms.domain.step_content import (
    AiReviewBlock,
    Block,
    CodeBlock,
    ExamBlock,
    FlashcardsBlock,
    H5PBlock,
    HtmlBlock,
    InteractiveVideoBlock,
    Question,
    TestBlock,
    TextBlock,
    VideoBlock,
)

from pydantic import BaseModel, TypeAdapter

BLOCK_ADAPTER: TypeAdapter[Block] = TypeAdapter(Block)
T = TypeVar("T", bound=BaseModel)


class VariantMismatchError(ValueError):
    """The variant does not have the structure of its source block."""

    def __init__(self, reason: str) -> None:
        """Keep a short machine reason (shown in the error params)."""
        super().__init__(reason)
        self.reason = reason


def block_hash(block: BaseModel) -> str:
    """Return the sha256 of the canonical JSON of a block (staleness key)."""
    data = block.model_dump(mode="json")
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def parse_block(data: dict[str, Any]) -> Block:
    """Validate block JSON (raises pydantic.ValidationError)."""
    return BLOCK_ADAPTER.validate_python(data)


def _ids(data: Any, container: str = "") -> Iterator[tuple[str, str]]:  # noqa: ANN401
    """Yield (list name, id) of every element with an id below a block."""
    if isinstance(data, dict):
        if container and isinstance(data.get("id"), str):
            yield container, data["id"]
        for key, value in data.items():
            yield from _ids(value, key if isinstance(value, list) else container)
    elif isinstance(data, list):
        for item in data:
            yield from _ids(item, container)


def structure(block: BaseModel) -> set[tuple[str, str]]:
    """Return the nested ids of a block with the list each one lives in."""
    return set(_ids(block.model_dump(mode="json")))


def _check_tables(source: BaseModel, variant: BaseModel) -> None:
    for src, var in zip(_questions(source), _questions(variant), strict=False):
        if src.table and var.table:
            if len(src.table.rows) != len(var.table.rows) or len(
                src.table.columns
            ) != len(var.table.columns):
                raise VariantMismatchError("table")


def check_variant(source: BaseModel, variant: BaseModel) -> None:
    """Raise VariantMismatchError unless the variant mirrors the source block."""
    if getattr(variant, "type", None) != getattr(source, "type", None):
        raise VariantMismatchError("type")
    if getattr(variant, "id", None) != getattr(source, "id", None):
        raise VariantMismatchError("block-id")
    if structure(variant) != structure(source):
        raise VariantMismatchError("ids")
    if isinstance(source, AiReviewBlock) and isinstance(variant, AiReviewBlock):
        if len(variant.criteria) != len(source.criteria):
            raise VariantMismatchError("criteria")
    if isinstance(source, TestBlock | ExamBlock):
        _check_tables(source, variant)


def _questions(block: BaseModel) -> list[Question]:
    if isinstance(block, TestBlock):
        return sorted(block.questions, key=lambda q: q.id)
    if isinstance(block, ExamBlock):
        found = [q for s in block.sections for m in s.modules for q in m.questions]
        return sorted(found, key=lambda q: q.id)
    return []


def _align(
    source: Sequence[T], variant: Sequence[T], merge: Callable[[T, T], T]
) -> list[T]:
    """Return the children in source order, merged with the variant's by id."""
    by_id = {getattr(item, "id", None): item for item in variant}
    result: list[T] = []
    for src in source:
        var = by_id.get(getattr(src, "id", None))
        result.append(src.model_copy(deep=True) if var is None else merge(src, var))
    return result


def _copy(model: T) -> T:
    return model.model_copy(deep=True)


def _keep(var: T, src: T, *names: str) -> T:
    """Return a copy of ``var`` with ``names`` taken from ``src``."""
    out = _copy(var)
    for name in names:
        setattr(out, name, _copy_value(getattr(src, name)))
    return out


def _copy_value(value: Any) -> Any:  # noqa: ANN401
    if isinstance(value, BaseModel):
        return _copy(value)
    if isinstance(value, list):
        return [_copy_value(item) for item in value]
    if isinstance(value, dict):
        return json.loads(json.dumps(value))
    return value


def _question(src: Question, var: Question) -> Question:
    out = _keep(var, src, "type", "points", "answer", "blanks", "random")
    out.formula = _copy_value(src.formula)
    out.code = _copy_value(src.code)
    if src.options is not None:
        out.options = _align(
            src.options,
            var.options or [],
            lambda s, v: _keep(v, s, "correct", "pinned"),
        )
    if src.pairs is not None:
        out.pairs = _align(src.pairs, var.pairs or [], lambda s, v: _copy(v))
    if src.table is not None:
        table = _copy(var.table) if var.table is not None else _copy(src.table)
        if len(table.rows) != len(src.table.rows) or len(table.columns) != len(
            src.table.columns
        ):
            table = _copy(src.table)
        table.correct = _copy_value(src.table.correct)
        out.table = table
    else:
        out.table = None
    return out


def _overlay_test(source: TestBlock, variant: TestBlock) -> Block:
    out = _keep(variant, source, "config")
    out.questions = _align(source.questions, variant.questions, _question)
    return out


def _overlay_flashcards(source: FlashcardsBlock, variant: FlashcardsBlock) -> Block:
    out = _copy(variant)
    out.cards = _align(source.cards, variant.cards, lambda s, v: _copy(v))
    return out


def _overlay_interactive_video(
    source: InteractiveVideoBlock, variant: InteractiveVideoBlock
) -> Block:
    out = _keep(variant, source, "source", "url", "file_id", "captions", "transcripts")
    out.interactions = _align(
        source.interactions,
        variant.interactions,
        lambda s, v: _interaction(s, v),
    )
    return out


def _overlay_exam(source: ExamBlock, variant: ExamBlock) -> Block:
    out = _keep(variant, source, "kind", "calculator", "scaling")
    out.sections = _align(source.sections, variant.sections, _exam_section)
    return out


def _overlay_code(source: CodeBlock, variant: CodeBlock) -> Block:
    out = _keep(
        variant,
        source,
        "runtime",
        "solution",
        "time_limit_ms",
        "memory_mb",
        "grading",
        "graded",
        "validate_format",
        "json_schema",
        "languages",
        "variants",
    )
    out.tests = _align(source.tests, variant.tests, lambda s, v: _keep(s, v, "name"))
    return out


def _overlay_ai_review(source: AiReviewBlock, variant: AiReviewBlock) -> Block:
    out = _keep(
        variant,
        source,
        "teacher_prompt",
        "output_template",
        "use_course_materials",
        "reference_files",
        "web_search",
        "external_sources",
        "private_topics",
        "max_submissions",
        "pass_threshold_pct",
        "accepted_types",
    )
    if len(variant.criteria) == len(source.criteria):
        out.criteria = [
            _keep(v, s, "max_score")
            for s, v in zip(source.criteria, variant.criteria, strict=True)
        ]
    else:
        out.criteria = _copy_value(source.criteria)
    return out


def _overlay_media(source: Block, variant: Block) -> Block | None:
    """Overlay the simple block types; ``None`` when the pair is not one of them."""
    if isinstance(source, TextBlock) and isinstance(variant, TextBlock):
        return _copy(variant)
    if isinstance(source, VideoBlock) and isinstance(variant, VideoBlock):
        return _keep(variant, source, "source", "url", "file_id", "captions")
    if isinstance(source, H5PBlock) and isinstance(variant, H5PBlock):
        return _keep(source, variant, "title")
    if isinstance(source, HtmlBlock) and isinstance(variant, HtmlBlock):
        return _keep(source, variant, "title")
    return None


def _overlay_graded(source: Block, variant: Block) -> Block | None:
    """Overlay the graded block types; ``None`` when the pair is not one of them."""
    if isinstance(source, TestBlock) and isinstance(variant, TestBlock):
        return _overlay_test(source, variant)
    if isinstance(source, ExamBlock) and isinstance(variant, ExamBlock):
        return _overlay_exam(source, variant)
    if isinstance(source, CodeBlock) and isinstance(variant, CodeBlock):
        return _overlay_code(source, variant)
    if isinstance(source, AiReviewBlock) and isinstance(variant, AiReviewBlock):
        return _overlay_ai_review(source, variant)
    return None


def _overlay(source: Block, variant: Block) -> Block:
    """Return the variant texts with the grading, media and files of the source."""
    simple = _overlay_media(source, variant)
    if simple is not None:
        return simple
    graded = _overlay_graded(source, variant)
    if graded is not None:
        return graded
    if isinstance(source, FlashcardsBlock) and isinstance(variant, FlashcardsBlock):
        return _overlay_flashcards(source, variant)
    if isinstance(source, InteractiveVideoBlock) and isinstance(
        variant, InteractiveVideoBlock
    ):
        return _overlay_interactive_video(source, variant)
    return _copy(source)


def _interaction(src: Any, var: Any) -> Any:  # noqa: ANN401
    out = _keep(var, src, "at_sec", "kind", "multiple", "points", "required", "pause")
    out.options = _align(
        src.options, var.options, lambda s, v: _keep(v, s, "correct", "pinned")
    )
    return out


def _exam_section(src: Any, var: Any) -> Any:  # noqa: ANN401
    out = _keep(var, src, "adaptive")
    out.modules = _align(src.modules, var.modules, _exam_module)
    return out


def _exam_module(src: Any, var: Any) -> Any:  # noqa: ANN401
    out = _keep(var, src, "time_limit_sec")
    out.questions = _align(src.questions, var.questions, _question)
    return out


def overlay_grading(source: Block, variant: Block) -> Block:
    """Return the variant with the source's grading data; check the structure.

    Raises:
        VariantMismatchError: The variant does not mirror the source.
    """
    check_variant(source, variant)
    return _overlay(source, variant)
