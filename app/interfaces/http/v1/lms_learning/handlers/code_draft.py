"""The learner's saved draft of a code block."""

from typing import Annotated
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_actor, get_container
from app.interfaces.http.v1.lms_learning.cache import PRIVATE_NO_STORE
from app.modules.lms.application.learning.code_drafts import LearningCodeDraftView
from app.shared.actor import Actor

from fastapi import Depends, Response

# Autosave is debounced in the player; the bound only stops a runaway script.
DRAFT_SAVE_LIMIT = 120
DRAFT_SAVE_WINDOW_SECONDS = 60


async def get_code_draft(
    step_id: UUID,
    block_id: str,
    response: Response,
    actor: Annotated[Actor, Depends(get_actor)],
    container: Annotated[Container, Depends(get_container)],
) -> LearningCodeDraftView:
    """Return my draft of a code block (empty fields when none is saved)."""
    response.headers["Cache-Control"] = PRIVATE_NO_STORE
    drafts = container.lms.learning.code_drafts
    view = await drafts.get(actor, step_id, block_id)
    return view if view is not None else LearningCodeDraftView()


async def put_code_draft(
    step_id: UUID,
    block_id: str,
    body: LearningCodeDraftView,
    response: Response,
    actor: Annotated[Actor, Depends(get_actor)],
    container: Annotated[Container, Depends(get_container)],
) -> LearningCodeDraftView:
    """Replace my draft of a code block."""
    response.headers["Cache-Control"] = PRIVATE_NO_STORE
    await container.rate_limiter.hit(
        f"lms:code-draft:{actor.user_id}",
        limit=DRAFT_SAVE_LIMIT,
        window_seconds=DRAFT_SAVE_WINDOW_SECONDS,
    )
    drafts = container.lms.learning.code_drafts
    view: LearningCodeDraftView = await drafts.save(actor, step_id, block_id, body)
    return view
