"""LMS Course tool `update_blocks`: a batch of block edits, all or nothing."""

from typing import Annotated, Any, Literal
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.errors import McpInvalidInputError
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.lms.block_args import parse_block
from app.interfaces.mcp.lms.block_patch import ensure_draft_access
from app.interfaces.mcp.lms.durable_once import AuthoringKey, durable_once
from app.interfaces.mcp.toolkit import ToolKit
from app.shared.lms_scopes import MODULES_WRITE

from pydantic import BaseModel, Field

SCOPE = MODULES_WRITE


class BlockOpArg(BaseModel):
    """One edit of the batch."""

    op: Literal["add", "update", "delete", "move"]
    block_id: str | None = Field(default=None, max_length=64)
    block: dict[str, Any] | None = None
    position: int | None = Field(default=None, ge=0)


def _prepare(
    ops: list[BlockOpArg],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Convert each op's block to the LMS shape; collect errors per op index."""
    prepared: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index, arg in enumerate(ops):
        block: dict[str, Any] | None = None
        block_id = arg.block_id
        if arg.block is not None:
            raw = dict(arg.block)
            given = raw.pop("id", None)
            block_id = block_id or (str(given) if given else None)
            try:
                block = {**parse_block(raw), "id": block_id or ""}
            except McpInvalidInputError as exc:
                reason = str((exc.params or {}).get("reason", exc))
                errors.append(
                    {
                        "index": index,
                        "block_id": block_id,
                        "field": "block",
                        "message": reason,
                    }
                )
        prepared.append(
            {
                "op": arg.op,
                "block_id": block_id,
                "block": block,
                "position": arg.position,
            }
        )
    return prepared, errors


async def run_block_ops(
    kit: ToolKit,
    step_id: UUID,
    ops: list[BlockOpArg],
    *,
    tool: str,
    key: str | None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Check draft access and course scope; apply the ops once per key."""
    actor = current_actor()
    prepared, errors = _prepare(ops)

    async def run() -> dict[str, Any]:
        return await kit.deps.lms_commands.apply_block_ops(
            actor, step_id, prepared, dry_run=dry_run, input_errors=errors
        )

    arguments = {
        "step_id": str(step_id),
        "ops": [o.model_dump(mode="json") for o in ops],
        "dry_run": dry_run,
    }
    return await durable_once(
        kit,
        actor,
        tool,
        None if dry_run else key,
        step_id,
        arguments,
        run,
        authorize=lambda: ensure_draft_access(kit, actor, step_id),
    )


def register(kit: ToolKit) -> None:
    """Register `update_blocks`."""

    @kit.tool(SCOPE, read_only=False, log=LogSpec(keep=("step_id", "dry_run")))
    async def update_blocks(
        step_id: Annotated[UUID, Field(description="Step id from get_course.")],
        ops: Annotated[
            list[BlockOpArg],
            Field(
                min_length=1,
                max_length=100,
                description=(
                    'Edits in order: {"op": "add"|"update"|"delete"|"move", '
                    '"block_id"?, "block"?, "position"?}. Blocks as '
                    "list_block_types describes them; an add whose block id "
                    "already exists updates that block."
                ),
            ),
        ],
        idempotency_key: AuthoringKey = None,
        dry_run: Annotated[
            bool, Field(description="Return the diff and errors; save nothing.")
        ] = False,
    ) -> dict[str, Any]:
        """Apply many block edits to one step draft in a single save.

        Every op is validated first with the editor's rules (runtimes, embeds,
        files); one error means nothing is saved, and `errors` lists each
        {index, block_id, field, message}. `diff` lists {op, block_id, type,
        changes}. Repeat a request with the same idempotency_key to get the first
        result (replayed=true) without duplicates. Never publishes.
        """
        return await run_block_ops(
            kit,
            step_id,
            ops,
            tool="update_blocks",
            key=idempotency_key,
            dry_run=dry_run,
        )
