"""Idempotent code grades: a retry with the same key replays the first result.

The client sends ``Idempotency-Key`` with a grade and the same key on its one
retry after a network error or a 502/503/504. The first request marks the key
pending and stores the result when it finishes; a retry with that key waits for
the result instead of grading (and counting an attempt) again. A failed grade
forgets the key, so the retry grades anew.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Annotated

from app.modules.lms.application.learning.grade_code import LearningGradeView
from app.modules.lms.domain.learning.code_grading import (
    MAX_GRADE_SECONDS,
    GradeInProgressError,
)

from fastapi import Header
from redis.asyncio import Redis

PENDING = "pending"
POLL_SECONDS = 0.25

IdempotencyKey = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        max_length=128,
        pattern=r"^[A-Za-z0-9_.:-]+$",
        description="A client-chosen key; a retry with it replays the first grade.",
    ),
]


async def graded_once(
    redis: Redis,
    scope: str,
    key: str | None,
    *,
    ttl_seconds: int,
    queue_seconds: float,
    grade: Callable[[], Awaitable[LearningGradeView]],
) -> LearningGradeView:
    """Run ``grade`` once per ``scope`` and ``key``; replay its result on a retry."""
    if key is None:
        return await grade()
    full_key = f"lms:grade-key:{scope}:{key}"
    deadline = time.monotonic() + MAX_GRADE_SECONDS + queue_seconds
    while not await redis.set(full_key, PENDING, nx=True, ex=ttl_seconds):
        stored = await redis.get(full_key)
        if stored is not None and stored != PENDING:
            return LearningGradeView.model_validate_json(stored)
        if time.monotonic() > deadline:
            raise GradeInProgressError
        await asyncio.sleep(POLL_SECONDS)
    try:
        view = await grade()
    except BaseException:
        await redis.delete(full_key)
        raise
    await redis.set(full_key, view.model_dump_json(), ex=ttl_seconds)
    return view
