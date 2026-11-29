"""LMS Course tool `set_video_checkpoints`.

Sets the pauses, captions and transcripts of an interactive video block.
"""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.lms.block_patch import (
    ensure_draft_access,
    keep_ids,
    load_block,
)
from app.interfaces.mcp.lms.durable_once import AuthoringKey, durable_once
from app.interfaces.mcp.toolkit import ToolKit
from app.modules.lms.domain.step_content import (
    Interaction,
    VideoCaption,
    VideoTranscript,
)
from app.shared.lms_scopes import MODULES_WRITE

from pydantic import Field

SCOPE = MODULES_WRITE


def _interaction_key(item: dict[str, Any]) -> tuple[float, str]:
    return float(item.get("at_sec") or 0), str(item.get("text") or "").strip()


def register(kit: ToolKit) -> None:
    """Register `set_video_checkpoints`."""

    @kit.tool(SCOPE, read_only=False, log=LogSpec(keep=("step_id",)))
    async def set_video_checkpoints(
        step_id: Annotated[UUID, Field(description="Step id from get_course.")],
        block_id: Annotated[
            str, Field(description="interactive_video block id from get_step.")
        ],
        interactions: Annotated[
            list[Interaction],
            Field(
                max_length=100,
                description=(
                    "The full list of checkpoints. A question: {at_sec, "
                    'kind: "question", text, options: [{text, correct}], '
                    "required: true}; a note or link: kind note/link."
                ),
            ),
        ],
        captions: Annotated[
            list[VideoCaption] | None,
            Field(
                max_length=3,
                description=(
                    "Caption tracks {lang, label, file_id} with a file_id from "
                    "upload_asset(kind=caption); omit to keep the current ones."
                ),
            ),
        ] = None,
        transcripts: Annotated[
            list[VideoTranscript] | None,
            Field(
                max_length=3,
                description="Transcripts {lang, text}; omit to keep the current ones.",
            ),
        ] = None,
        idempotency_key: AuthoringKey = None,
    ) -> dict[str, Any]:
        """Replace the checkpoints of an interactive video in a step draft.

        The list replaces all checkpoints. A checkpoint keeps its id when you pass
        the id, or when its time and text match an existing one, so answers already
        given stay attached and a repeated call never duplicates checkpoints.
        Required questions must be answered to complete the video. Publish is a
        separate step.
        """
        actor = current_actor()
        payload = [i.model_dump(mode="json") for i in interactions]
        caption_list = (
            None if captions is None else [c.model_dump(mode="json") for c in captions]
        )
        transcript_list = (
            None
            if transcripts is None
            else [t.model_dump(mode="json") for t in transcripts]
        )

        async def run() -> dict[str, Any]:
            block = await load_block(
                kit, actor, step_id, block_id, ("interactive_video",)
            )
            old = [i for i in block.get("interactions") or [] if isinstance(i, dict)]
            merged = keep_ids(old, payload, _interaction_key)
            by_id = {str(i.get("id")): i for i in old if i.get("id")}
            for item in merged:
                previous = by_id.get(str(item["id"]), {})
                item["options"] = keep_ids(
                    previous.get("options") or [],
                    item.get("options") or [],
                    lambda o: str(o.get("text", "")).strip(),
                )
            block["interactions"] = merged
            if caption_list is not None:
                block["captions"] = caption_list
            if transcript_list is not None:
                block["transcripts"] = transcript_list
            return await kit.deps.lms_ops.update_block(actor, step_id, block_id, block)

        arguments = {
            "step_id": step_id,
            "block_id": block_id,
            "interactions": payload,
            "captions": caption_list,
            "transcripts": transcript_list,
        }
        return await durable_once(
            kit,
            actor,
            "set_video_checkpoints",
            idempotency_key,
            step_id,
            arguments,
            run,
            authorize=lambda: ensure_draft_access(kit, actor, step_id),
        )
