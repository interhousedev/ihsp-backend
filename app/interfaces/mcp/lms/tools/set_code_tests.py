"""LMS Course tool `set_code_tests`: replace the automatic tests of a code block."""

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
from app.shared.lms_scopes import MODULES_WRITE

from pydantic import BaseModel, Field

SCOPE = MODULES_WRITE


class CodeTestInput(BaseModel):
    """One automatic test: the program gets `stdin` and must print the output."""

    id: str = Field(default="", max_length=36, description="Keep to update a test.")
    name: str = Field(min_length=1, max_length=200)
    stdin: str = Field(default="", max_length=10_000)
    expected_stdout: str = Field(
        max_length=10_000,
        description=(
            "Exact stdout, trailing whitespace ignored. SQL: only the result rows,"
            ' no header, cells joined with " | " (e.g. "1 | Alice").'
        ),
    )
    hidden: bool = Field(
        default=False, description="Hidden tests are graded but not shown."
    )


def register(kit: ToolKit) -> None:
    """Register `set_code_tests`."""

    @kit.tool(SCOPE, read_only=False, log=LogSpec(keep=("step_id",)))
    async def set_code_tests(
        step_id: Annotated[UUID, Field(description="Step id from get_course.")],
        block_id: Annotated[str, Field(description="Code block id from get_step.")],
        tests: Annotated[
            list[CodeTestInput],
            Field(max_length=30, description="The full list of tests, in order."),
        ],
        idempotency_key: AuthoringKey = None,
    ) -> dict[str, Any]:
        """Replace the tests of a code block in a step draft (ids are kept).

        The list replaces all tests: a test missing from it is removed. A test keeps
        its id when you pass the id, or when its name matches an existing test, so a
        repeated call never duplicates tests. For C, C++ and other server runtimes
        set `grading: "isolated"` on the block (update_block) so the tests run on
        the server; list_block_types shows which runtimes support it. Publish is a
        separate step.
        """
        actor = current_actor()
        payload = [test.model_dump() for test in tests]

        async def run() -> dict[str, Any]:
            block = await load_block(kit, actor, step_id, block_id, ("code",))
            old = [t for t in block.get("tests") or [] if isinstance(t, dict)]
            codes = {str(t.get("id")): t.get("code", "") for t in old}
            merged = keep_ids(old, payload, lambda t: str(t.get("name", "")).strip())
            block["tests"] = [
                {**t, "code": codes.get(str(t["id"]), "")} if t["id"] else t
                for t in merged
            ]
            return await kit.deps.lms_ops.update_block(actor, step_id, block_id, block)

        return await durable_once(
            kit,
            actor,
            "set_code_tests",
            idempotency_key,
            step_id,
            {"step_id": step_id, "block_id": block_id, "tests": payload},
            run,
            authorize=lambda: ensure_draft_access(kit, actor, step_id),
        )
