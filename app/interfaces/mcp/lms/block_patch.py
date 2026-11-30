"""Replace a list inside one block of a step draft, keeping the ids of known items.

Used by `set_code_tests` and `set_video_checkpoints`. An item keeps its id when the
caller passes it, or when it matches an existing item by its natural key (the test
name, the interaction time and text); a new item gets a server id on save.
"""

from collections.abc import Callable, Hashable, Sequence
from typing import Any
from uuid import UUID

from app.interfaces.mcp.errors import McpInvalidInputError
from app.interfaces.mcp.lms.course_scope import (
    allowed_courses,
    course_id_of,
    ensure_allowed,
)
from app.interfaces.mcp.toolkit import ToolKit
from app.shared.actor import Actor

NaturalKey = Callable[[dict[str, Any]], Hashable]


def _blocks(draft: dict[str, Any]) -> list[dict[str, Any]]:
    content = draft.get("content")
    if isinstance(content, dict):
        return list(content.get("blocks") or [])
    return list(draft.get("blocks") or [])


async def ensure_draft_access(kit: ToolKit, actor: Actor, step_id: UUID) -> None:
    """Check now that the actor may edit the draft and the connector may see it.

    Always reads the draft (the LMS use case refuses a revoked editor), unlike
    `ensure_step`, which reads only for a restricted connector.
    """
    draft = await kit.deps.lms_queries.step_draft(step_id, actor)
    ensure_allowed(await allowed_courses(kit, actor), course_id_of(draft))


async def load_block(
    kit: ToolKit, actor: Actor, step_id: UUID, block_id: str, types: Sequence[str]
) -> dict[str, Any]:
    """Return the block of the draft; refuse a missing block or another type."""
    draft = await kit.deps.lms_queries.step_draft(step_id, actor)
    ensure_allowed(await allowed_courses(kit, actor), course_id_of(draft))
    for block in _blocks(draft):
        if block.get("id") == block_id:
            if block.get("type") not in types:
                raise McpInvalidInputError(
                    params={
                        "reason": f"block {block_id} is a {block.get('type')} block, "
                        f"not {' or '.join(types)}"
                    }
                )
            return dict(block)
    raise McpInvalidInputError(
        params={"reason": f"block {block_id} is not in the step; see get_step"}
    )


def keep_ids(
    old: Sequence[dict[str, Any]],
    new: Sequence[dict[str, Any]],
    natural_key: NaturalKey,
) -> list[dict[str, Any]]:
    """Give new items without an id the id of the old item with the same key."""
    known = {str(item.get("id")) for item in old if item.get("id")}
    by_key: dict[Hashable, str] = {}
    for item in old:
        if item.get("id"):
            by_key.setdefault(natural_key(item), str(item["id"]))
    used = {str(item["id"]) for item in new if item.get("id") in known}
    result: list[dict[str, Any]] = []
    for item in new:
        current = dict(item)
        if not current.get("id"):
            reuse = by_key.get(natural_key(current))
            if reuse is not None and reuse not in used:
                current["id"] = reuse
                used.add(reuse)
            else:
                current["id"] = ""
        result.append(current)
    return result
