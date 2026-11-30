"""Use case: a learner's saved draft of a code block (source, stdin, web files).

Only an enrolled student the step is open to may read or write a draft, and only
for a code block of the live step. The draft is private to the learner; it is
never graded and never shown to staff.
"""

from typing import Annotated
from uuid import UUID

from app.modules.lms.application.learning.audience import AudienceGate
from app.modules.lms.application.learning.next_card import require_enrolled
from app.modules.lms.application.learning.revision_loading import load_revision
from app.modules.lms.application.learning.types import UowFactory
from app.modules.lms.domain.learning.errors import BlockNotFoundError
from app.modules.lms.domain.step_content import CodeBlock
from app.modules.lms.ports.learning.code_draft_store import CodeDraft, CodeDraftStore
from app.shared.actor import Actor
from app.shared.contracts.lms_blocks import CodeRuntime

from pydantic import BaseModel, Field

MAX_SOURCE_CHARS = 100_000
MAX_LANGUAGES = 8
MAX_STDIN_CHARS = 10_000
MAX_WEB_FILE_CHARS = 50_000
DraftSource = Annotated[str, Field(max_length=MAX_SOURCE_CHARS)]


class LearningCodeFilesView(BaseModel):
    """The web preview files of a draft."""

    html: str = Field(default="", max_length=MAX_WEB_FILE_CHARS)
    css: str = Field(default="", max_length=MAX_WEB_FILE_CHARS)
    js: str = Field(default="", max_length=MAX_WEB_FILE_CHARS)


class LearningCodeDraftView(BaseModel):
    """A learner's draft of a code block; empty when nothing was saved."""

    source: str = Field(default="", max_length=MAX_SOURCE_CHARS)
    stdin: str = Field(default="", max_length=MAX_STDIN_CHARS)
    files: LearningCodeFilesView | None = None
    runtime: CodeRuntime | None = Field(
        default=None, description="The language picked last (multi-language block)."
    )
    sources: dict[CodeRuntime, DraftSource] = Field(
        default_factory=dict,
        max_length=MAX_LANGUAGES,
        description="The learner's code per language of a multi-language block.",
    )


class CodeDrafts:
    """Read and save the learner's own draft of a code block."""

    def __init__(
        self, uow_factory: UowFactory, store: CodeDraftStore, gate: AudienceGate
    ) -> None:
        """Store collaborators."""
        self.uow_factory = uow_factory
        self.store = store
        self.gate = gate

    async def _require_block(self, actor: Actor, step_id: UUID, block_id: str) -> None:
        async with self.uow_factory() as uow:
            context = await require_enrolled(uow, actor, step_id, self.gate)
            revision = await load_revision(uow, context.live_step.revision_id)
        if not any(
            isinstance(b, CodeBlock) and b.id == block_id
            for b in revision.content.blocks
        ):
            raise BlockNotFoundError(params={"block_id": block_id})

    async def get(
        self, actor: Actor, step_id: UUID, block_id: str
    ) -> LearningCodeDraftView | None:
        """Return my draft, or None when I have not saved one."""
        await self._require_block(actor, step_id, block_id)
        draft = await self.store.get(actor.user_id, step_id, block_id)
        if draft is None:
            return None
        return LearningCodeDraftView(
            source=draft.source,
            stdin=draft.stdin,
            files=None if draft.files is None else LearningCodeFilesView(**draft.files),
            runtime=draft.runtime,
            sources=draft.sources or {},
        )

    async def save(
        self, actor: Actor, step_id: UUID, block_id: str, body: LearningCodeDraftView
    ) -> LearningCodeDraftView:
        """Replace my draft."""
        await self._require_block(actor, step_id, block_id)
        files = None if body.files is None else body.files.model_dump()
        await self.store.save(
            actor.user_id,
            step_id,
            block_id,
            CodeDraft(
                source=body.source,
                stdin=body.stdin,
                files=files,
                runtime=body.runtime,
                sources={str(k): v for k, v in body.sources.items()} or None,
            ),
        )
        return body
