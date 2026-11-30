"""LMS Course tool `delete_section`: the outline `remove_section` op of the editor."""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.lms.course_scope import ensure_course
from app.interfaces.mcp.toolkit import ToolKit
from app.shared.lms_scopes import MODULES_WRITE

from pydantic import Field

SCOPE = MODULES_WRITE


def register(kit: ToolKit) -> None:
    """Register `delete_section`."""

    @kit.tool(
        SCOPE, read_only=False, destructive=True, log=LogSpec(keep=("course_id",))
    )
    async def delete_section(
        course_id: Annotated[UUID, Field(description="Course id from list_courses.")],
        section_id: Annotated[
            str, Field(min_length=1, description="Section id from get_course.")
        ],
    ) -> dict[str, Any]:
        """Remove an EMPTY section from a course draft; returns the draft outline.

        Delete or move its steps first (delete_step, move_step): a section that
        still has steps is refused. Students see the change only after publishing.
        """
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        return await kit.deps.lms_commands.delete_module(actor, course_id, section_id)
