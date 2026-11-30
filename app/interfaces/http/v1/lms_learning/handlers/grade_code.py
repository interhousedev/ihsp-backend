"""The route that grades a code block on the server (isolated grading)."""

from typing import Annotated
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_actor, get_container
from app.interfaces.http.v1.lms_learning.cache import PRIVATE_NO_STORE
from app.interfaces.http.v1.lms_learning.grade_replay import (
    IdempotencyKey,
    graded_once,
)
from app.modules.lms.application.learning.grade_code import LearningGradeView
from app.modules.lms.domain.learning.code_grading import MAX_WASM_BYTES
from app.shared.actor import Actor
from app.shared.contracts.lms_blocks import CodeRuntime

from fastapi import Depends, Response
from pydantic import BaseModel, Field

# Each grade runs every test under the block's limits; the per-minute bound
# (IHSP_LMS__CODE_GRADE_PER_MINUTE) keeps one learner from occupying the pool.
GRADE_WINDOW_SECONDS = 60


class LearningGradeBody(BaseModel):
    """`POST .../grade`: the source (Python, JavaScript, SQL) or C/C++ WASI module.

    ``stdin`` is accepted for parity with a run; grading uses each test's input.
    """

    source: str | None = Field(default=None, max_length=100_000)
    wasm_b64: str | None = Field(
        default=None,
        description="Base64 of the WASI module (C, C++); at most 8 MB decoded.",
    )
    stdin: str | None = Field(default=None, max_length=10_000)
    runtime: CodeRuntime | None = Field(
        default=None,
        description=(
            "The language the learner picked; one of the block's `languages`. "
            "Omitted: the block's default runtime."
        ),
    )


async def grade_code(
    step_id: UUID,
    block_id: str,
    body: LearningGradeBody,
    response: Response,
    actor: Annotated[Actor, Depends(get_actor)],
    container: Annotated[Container, Depends(get_container)],
    idempotency_key: IdempotencyKey = None,
) -> LearningGradeView:
    """Grade my submission against the block's tests on the server and keep the score.

    Hidden tests report only whether they passed and an error category. A retry
    with the same ``Idempotency-Key`` returns the first grade without grading or
    counting it again.
    """
    response.headers["Cache-Control"] = PRIVATE_NO_STORE
    limits = container.settings.lms

    async def grade() -> LearningGradeView:
        await container.rate_limiter.hit(
            f"lms:grade:{actor.user_id}",
            limit=limits.code_grade_per_minute,
            window_seconds=GRADE_WINDOW_SECONDS,
        )
        view: LearningGradeView = await container.lms.learning.grade_code.execute(
            actor, step_id, block_id, body.source, body.wasm_b64, body.runtime
        )
        return view

    return await graded_once(
        container.redis,
        f"{actor.user_id}:{step_id}:{block_id}",
        idempotency_key,
        ttl_seconds=limits.code_grade_idempotency_seconds,
        queue_seconds=limits.code_grade_queue_seconds,
        grade=grade,
    )


GRADE_RESPONSES: dict[int | str, dict[str, str]] = {
    413: {"description": f"The WASI module is larger than {MAX_WASM_BYTES} bytes."},
    409: {"description": "A grade with this Idempotency-Key is still running."},
    429: {"description": "Too many grade requests; see Retry-After."},
    503: {"description": "Every grading slot is busy; see Retry-After."},
}
