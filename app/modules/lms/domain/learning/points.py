"""Points of tests: what an attempt can earn and what a student has earned.

Learners see "12 out of 28 points" per step and per course. A test block is
worth the points of one attempt: all questions, or the best ``pool_size`` ones
when attempts draw a random pool, so a perfect attempt never beats the total.
"""

from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from app.modules.lms.domain.learning.exam import exam_max_points
from app.modules.lms.domain.learning.variant import points_of
from app.modules.lms.domain.step_content import (
    CodeBlock,
    ExamBlock,
    H5PBlock,
    HtmlBlock,
    InteractiveVideoBlock,
    TestBlock,
)

H5P_POINTS = Decimal(1)
# Code and HTML widgets are graded in the learner's browser, so their score is
# self-reported and unverified: a pass completes the block but earns no points,
# and so never counts toward a certificate score.
WIDGET_POINTS = Decimal(0)
# A code block graded on the server (``grading="isolated"``) has a verified
# score, so it earns points like an H5P block.
ISOLATED_CODE_POINTS = Decimal(1)


def block_max_points(block: TestBlock) -> Decimal:
    """Return the points of a perfect attempt at the test block."""
    points = sorted((points_of(question) for question in block.questions), reverse=True)
    pool = block.config.pool_size
    if pool is not None and 0 < pool < len(points):
        points = points[:pool]
    return sum_points(points)


def earned_points(best: Decimal | None, total: Decimal) -> Decimal:
    """Return the best score of a block kept between 0 and the block's points.

    A test can shrink in a later version of the course; the student's earlier
    result then counts up to the new total.
    """
    if best is None or best <= 0:
        return Decimal(0)
    return min(best, total)


def sum_points(values: Iterable[Decimal]) -> Decimal:
    """Return the sum of decimals (``0`` for none)."""
    return sum(values, Decimal(0))


def scored_block_max_points(
    block: H5PBlock | InteractiveVideoBlock | CodeBlock | HtmlBlock | ExamBlock,
) -> Decimal:
    """Return the points of an H5P block, a graded widget (none), a video, an exam.

    An exam is worth the points of its harder path (see ``exam_max_points``).
    """
    if isinstance(block, ExamBlock):
        return exam_max_points(block)
    if isinstance(block, H5PBlock):
        return H5P_POINTS
    if isinstance(block, CodeBlock) and block.grading == "isolated":
        return ISOLATED_CODE_POINTS
    if isinstance(block, CodeBlock | HtmlBlock):
        return WIDGET_POINTS
    return sum_points(
        Decimal(str(i.points)) for i in block.interactions if i.kind == "question"
    )


def scored_earned_points(stored: Mapping[str, Any] | None, total: Decimal) -> Decimal:
    """Return the points a stored H5P, widget or interactive video result earned."""
    if not stored:
        return Decimal(0)
    if stored.get("kind") == "widget" and not stored.get("verified"):
        return Decimal(0)
    if stored.get("kind") in ("h5p", "widget", "exam"):
        share = Decimal(str(stored.get("pct", 0))) / 100
        return earned_points(total * share, total)
    return earned_points(Decimal(str(stored.get("score", 0))), total)
