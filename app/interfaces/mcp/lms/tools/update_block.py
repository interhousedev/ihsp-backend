"""LMS Course tool `update_block`."""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.errors import McpInvalidInputError
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.lms.block_args import parse_block
from app.interfaces.mcp.lms.course_scope import ensure_step
from app.interfaces.mcp.lms.durable_once import AuthoringKey
from app.interfaces.mcp.lms.tools.update_blocks import BlockOpArg, run_block_ops
from app.interfaces.mcp.toolkit import ToolKit
from app.shared.lms_scopes import MODULES_WRITE

from pydantic import Field

SCOPE = MODULES_WRITE


def register(kit: ToolKit) -> None:
    """Register `update_block`."""

    @kit.tool(SCOPE, read_only=False, log=LogSpec(keep=("step_id",)))
    async def update_block(
        step_id: Annotated[UUID, Field(description="Step id from get_course.")],
        block_id: Annotated[str, Field(description="Block id from get_step.")],
        block: Annotated[
            dict[str, Any],
            Field(
                description=(
                    "The new block: an object with `type` and that type's fields, "
                    "as list_block_types describes them."
                )
            ),
        ],
        idempotency_key: AuthoringKey = None,
    ) -> dict[str, Any]:
        """Replace a block of a step draft with new content (same position).

        The block type may change, and any type from list_block_types works.
        Example: block={"type": "text", "html": "<p>New text</p>"}. Text blocks
        take sanitized HTML (p, br, h2-h4, strong, em, u, s, code, pre,
        blockquote, ul, ol, li, a, img, table, tr, th, td, hr, sub, sup; math in
        <span class="math-inline"> or "math-display"). Read block ids
        with get_step. A wrong field is refused with its path.
        """
        if idempotency_key is not None:
            result = await run_block_ops(
                kit,
                step_id,
                [BlockOpArg(op="update", block_id=block_id, block=block)],
                tool="update_block",
                key=idempotency_key,
            )
            if result.get("errors"):
                raise McpInvalidInputError(params={"reason": str(result["errors"])})
            return result
        actor = current_actor()
        await ensure_step(kit, actor, step_id)
        return await kit.deps.lms_ops.update_block(
            actor, step_id, block_id, parse_block(block)
        )
