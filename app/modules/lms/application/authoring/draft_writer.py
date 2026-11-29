"""Preparing and applying step drafts: server IDs, hashes, file references."""

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.lms.application.html_images import image_file_ids
from app.modules.lms.application.learning.ai_review import (
    reference_file_ids,
    require_reference_access,
)
from app.modules.lms.domain.authoring.content_edit import (
    caption_file_ids,
    collect_ids,
    extract_file_ids,
    video_file_ids,
)
from app.modules.lms.domain.authoring.entities import CourseStep, StepRevision
from app.modules.lms.domain.authoring.enums import StepVia
from app.modules.lms.domain.authoring.errors import (
    ContentInvalidError,
    FileMissingError,
)
from app.modules.lms.domain.authoring.hashing import canonical_json
from app.modules.lms.domain.step_content import (
    StepContent,
    assign_ids,
    canonical_hash,
)
from app.modules.lms.ports.authoring.unit_of_work import AuthoringUnitOfWork
from app.shared.actor import Actor
from app.shared.contracts.files import FilePurpose, FilesApi

UNUSABLE_FILE_STATUSES = frozenset({"deleted", "rejected"})
VIDEO_FILE_STATUSES = frozenset({"processing", "ready"})
MAX_CONTENT_BYTES = 1_000_000  # a step is 5-20 KB; this only stops abuse


@dataclass(frozen=True, slots=True)
class PreparedContent:
    """Step content ready to store: IDs assigned, hashed, files checked."""

    content: dict[str, Any]
    content_hash: str
    file_ids: list[UUID]

    @classmethod
    def from_revision(cls, revision: StepRevision) -> "PreparedContent":
        """Reuse the already validated content of an immutable revision."""
        return cls(
            content=dict(revision.content),
            content_hash=revision.content_hash,
            file_ids=list(revision.file_ids),
        )


class StepDraftWriter:
    """Validates step content and writes it to a step's working copy."""

    def __init__(
        self,
        files: FilesApi,
        exam_params: Callable[[Iterable[object]], Awaitable[None]] | None = None,
    ) -> None:
        """Store the files API and the exam template parameter check."""
        self.files = files
        self.exam_params = exam_params

    async def prepare(
        self,
        uow: AuthoringUnitOfWork,
        step: CourseStep,
        content: StepContent,
        *,
        actor: Actor | None = None,
    ) -> PreparedContent:
        """Assign server IDs, hash the content and check the files it references.

        Known IDs are those in the current draft and, only when the content brings
        an ID the draft does not have, in every revision of the step (LMS-23).
        AI review reference files new to the draft must be readable by `actor`.
        """
        existing = collect_ids(step.draft)
        incoming = collect_ids(content.model_dump(mode="json"))
        if incoming - existing:
            existing |= await uow.revisions.known_ids(step.id)
        await require_reference_access(
            self.files,
            actor,
            content.model_dump(mode="json"),
            set(reference_file_ids(step.draft or {})),
        )
        # Only images already shown as images in the draft were vetted; a file id
        # recorded through a link or other reference is not, so it is checked here.
        new_images = image_file_ids(content.blocks) - image_file_ids(
            (step.draft or {}).get("blocks", [])
        )

        async def is_staff(owner_id: UUID) -> bool:
            return await uow.staff.get(step.course_id, owner_id) is not None

        await self.require_image_owners(new_images, is_staff)
        return await self._finish(content, existing)

    async def prepare_new(
        self, content: StepContent, *, actor: Actor | None = None
    ) -> PreparedContent:
        """Prepare the first content of a step that is being created.

        There are no known IDs yet, so every ID in the content is assigned by the
        server; otherwise the same checks as `prepare`.
        """
        await require_reference_access(
            self.files, actor, content.model_dump(mode="json"), set()
        )

        async def is_actor(owner_id: UUID) -> bool:
            return actor is not None and owner_id == actor.user_id

        await self.require_image_owners(image_file_ids(content.blocks), is_actor)
        return await self._finish(content, set())

    async def _finish(
        self, content: StepContent, existing: set[str]
    ) -> PreparedContent:
        if self.exam_params is not None:
            await self.exam_params(content.blocks)
        try:
            assigned = assign_ids(content, existing)
        except ValueError as exc:
            raise ContentInvalidError(
                params={"reason": "duplicate-ids"}, support_details=str(exc)
            ) from exc
        data = assigned.model_dump(mode="json")
        if len(canonical_json(data).encode()) > MAX_CONTENT_BYTES:
            raise ContentInvalidError(
                params={"reason": "too-large", "max_bytes": MAX_CONTENT_BYTES}
            )
        file_ids = extract_file_ids(data)
        await self.require_files(file_ids)
        await self.require_purpose(
            video_file_ids(data), FilePurpose.LMS_VIDEO, "video-file"
        )
        await self.require_purpose(
            caption_file_ids(data), FilePurpose.LMS_CAPTIONS, "caption-file"
        )
        return PreparedContent(data, canonical_hash(assigned), file_ids)

    async def require_files(self, file_ids: list[UUID]) -> None:
        """Raise FileMissingError if a referenced file does not exist."""
        if not file_ids:
            return
        found = await self.files.get_many(file_ids)
        missing = [
            str(fid)
            for fid in file_ids
            if fid not in found or found[fid].status in UNUSABLE_FILE_STATUSES
        ]
        if missing:
            raise FileMissingError(params={"file_ids": missing})

    async def require_image_owners(
        self, file_ids: set[UUID], allowed: Callable[[UUID], Awaitable[bool]]
    ) -> None:
        """Raise ContentInvalidError unless each new text image has an allowed owner.

        A step shows only the images recorded in its ``file_ids``; this is where an
        image gets in, so a file of someone outside the course staff never does.
        """
        if not file_ids:
            return
        found = await self.files.get_many(sorted(file_ids))
        wrong = [
            str(fid)
            for fid in sorted(file_ids)
            if fid in found
            and (found[fid].confidential or not await allowed(found[fid].owner_id))
        ]
        if wrong:
            raise ContentInvalidError(
                params={"reason": "image-file", "file_ids": wrong}
            )

    async def require_purpose(
        self, file_ids: list[UUID], purpose: FilePurpose, reason: str
    ) -> None:
        """Raise ContentInvalidError unless each file is a finished upload of it."""
        if not file_ids:
            return
        found = await self.files.get_many(file_ids)
        wrong = [
            str(fid)
            for fid in file_ids
            if fid not in found
            or found[fid].purpose != purpose
            or found[fid].status not in VIDEO_FILE_STATUSES
        ]
        if wrong:
            raise ContentInvalidError(params={"reason": reason, "file_ids": wrong})

    @staticmethod
    def apply(
        step: CourseStep,
        prepared: PreparedContent,
        *,
        by: UUID,
        via: StepVia,
        now: datetime,
    ) -> None:
        """Set the draft on the entity and bump its lock version."""
        step.draft = prepared.content
        step.draft_hash = prepared.content_hash
        step.file_ids = list(prepared.file_ids)
        step.draft_updated_by = by
        step.draft_updated_at = now
        step.draft_updated_via = via
        step.lock_version += 1
