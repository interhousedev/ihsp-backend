"""LMS Course badge tools: templates, list, AI draft, create, update, delete.

Each wraps the use case of the matching route of `lms_learning/badges.py` or
`lms_learning/badge_authoring.py`; the use cases check `review`/`edit` on the course.
"""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import WRITE_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.lms.course_scope import ensure_course
from app.interfaces.mcp.lms.durable_once import AuthoringKey, durable_once
from app.interfaces.mcp.toolkit import ToolKit
from app.modules.lms.application.badges import BadgeInput
from app.shared.lms_scopes import COURSES_READ, COURSES_WRITE

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

COURSE_ID = Annotated[UUID, Field(description="Course id from list_courses.")]
BADGE_ID = Annotated[UUID, Field(description="Badge id from list_course_badges.")]
BADGE = Annotated[
    BadgeInput,
    Field(
        description=(
            "name and description in en/ru/uz, design {icon, shape, color #rrggbb} "
            "and the rule tree (draft_course_badge suggests one)."
        )
    ),
]


def _badges(kit: ToolKit) -> Any:  # noqa: ANN401 - BadgeService
    if kit.deps.lms_badges is None:
        raise ToolError("Badges are not available on this server.")
    return kit.deps.lms_badges


def _authoring(kit: ToolKit) -> Any:  # noqa: ANN401 - BadgeAuthoringServices
    if kit.deps.lms_badge_authoring is None:
        raise ToolError("Badge drafting is not available on this server.")
    return kit.deps.lms_badge_authoring


def register(kit: ToolKit) -> None:
    """Register the badge tools."""
    _register_read(kit)
    _register_write(kit)


def _register_read(kit: ToolKit) -> None:
    """Register the read-only badge tools."""

    @kit.tool(COURSES_READ)
    async def list_badge_templates() -> dict[str, Any]:
        """List the badge templates with their tunable parameters and scope."""
        current_actor()
        items = _authoring(kit).templates.execute(None)
        return {
            "items": [
                {
                    "code": t.code,
                    "params": [
                        {
                            "name": p.name,
                            "min": p.min,
                            "max": p.max,
                            "default": p.default,
                        }
                        for p in t.params
                    ],
                    "scope": str(t.scope),
                }
                for t in items
            ]
        }

    @kit.tool(COURSES_READ)
    async def list_course_badges(course_id: COURSE_ID) -> dict[str, Any]:
        """List the badges of a course with their rules and award counts."""
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        view = await _badges(kit).list_course(actor, course_id)
        return dict(view.model_dump(mode="json"))


def _register_write(kit: ToolKit) -> None:
    """Register the badge tools that change or draft badges."""

    @kit.tool(
        COURSES_WRITE,
        read_only=False,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("course_id",)),
    )
    async def draft_course_badge(
        course_id: COURSE_ID,
        prompt: Annotated[
            str,
            Field(
                min_length=1,
                max_length=500,
                description="What the badge rewards, e.g. 'all tests above 90%'.",
            ),
        ],
    ) -> dict[str, Any]:
        """Suggest a badge rule and names from a wish; nothing is stored.

        Pass the result's name, description and rule (with a design) to
        create_course_badge to save it.
        """
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        d = await _authoring(kit).draft.execute(actor, course_id, prompt)
        return {
            "template": d.template,
            "params": d.params,
            "rule": d.rule,
            "name": d.name,
            "description": d.description,
        }

    @kit.tool(
        COURSES_WRITE,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("course_id",)),
    )
    async def create_course_badge(
        course_id: COURSE_ID, badge: BADGE, idempotency_key: AuthoringKey = None
    ) -> dict[str, Any]:
        """Create a course badge with its design and rule (awards follow the rule)."""
        actor = current_actor()

        async def authorize() -> None:
            await ensure_course(kit, actor, course_id)
            await kit.deps.lms_ops.settings(actor, course_id)  # needs edit access

        async def run() -> dict[str, Any]:
            view = await _badges(kit).create(actor, course_id, badge)
            return dict(view.model_dump(mode="json"))

        arguments = {"course_id": course_id, "badge": badge.model_dump(mode="json")}
        return await durable_once(
            kit,
            actor,
            "create_course_badge",
            idempotency_key,
            None,
            arguments,
            run,
            authorize=authorize,
        )

    @kit.tool(COURSES_WRITE, read_only=False, log=LogSpec(keep=("course_id",)))
    async def update_course_badge(
        course_id: COURSE_ID, badge_id: BADGE_ID, badge: BADGE
    ) -> dict[str, Any]:
        """Replace a badge's texts, design and rule; awards already given stay."""
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        view = await _badges(kit).update(actor, course_id, badge_id, badge)
        return dict(view.model_dump(mode="json"))

    @kit.tool(
        COURSES_WRITE,
        read_only=False,
        destructive=True,
        log=LogSpec(keep=("course_id",)),
    )
    async def delete_course_badge(
        course_id: COURSE_ID, badge_id: BADGE_ID
    ) -> dict[str, Any]:
        """Delete a course badge and all its awards."""
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        await _badges(kit).delete(actor, course_id, badge_id)
        return {"badge_id": str(badge_id), "deleted": True}
