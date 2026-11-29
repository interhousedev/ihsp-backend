"""Use case: apply a batch of block edits to a step draft, all or nothing (MCP).

Every operation is checked first with the validators of the web editor (the
step content model, with its runtime and embed rules). One error means nothing
is saved; a dry run returns the diff without saving. Publishing is separate.
"""

from dataclasses import dataclass
from typing import Any, Final, Literal
from uuid import UUID

from app.modules.lms.application.authoring.get_step_draft import GetStepDraft
from app.modules.lms.application.authoring.save_step_draft import SaveStepDraft
from app.modules.lms.domain.authoring.content_edit import (
    strip_empty_ids,
    with_block_appended,
    with_block_moved,
    with_block_removed,
    with_block_replaced,
)
from app.modules.lms.domain.authoring.enums import StepVia
from app.modules.lms.domain.authoring.errors import DraftConflictError
from app.modules.lms.domain.step_content import Block, StepContent
from app.shared.actor import Actor

from pydantic import TypeAdapter, ValidationError

BlockOpKind = Literal["add", "update", "delete", "move"]
_BLOCK: Final[TypeAdapter[Any]] = TypeAdapter(Block)
_NEW: Final = "__new-op-"  # id of a block added by this batch, before saving


def _without_placeholders(raw: dict[str, Any]) -> dict[str, Any]:
    """Return the content with the batch's placeholder ids emptied."""
    blocks = [
        {**b, "id": ""} if str(b.get("id", "")).startswith(_NEW) else b
        for b in raw.get("blocks", [])
    ]
    cleaned: dict[str, Any] = strip_empty_ids({**raw, "blocks": blocks})
    return cleaned


@dataclass(frozen=True, slots=True)
class BlockOp:
    """One edit; `block` is in the LMS shape (validated again here)."""

    op: BlockOpKind
    block_id: str | None = None
    block: dict[str, Any] | None = None
    position: int | None = None


@dataclass(frozen=True, slots=True)
class BlockOpError:
    """Why an operation was refused: its index, block and field."""

    index: int
    block_id: str | None
    field: str
    message: str

    def as_dict(self) -> dict[str, Any]:
        """Return the JSON form."""
        return {
            "index": self.index,
            "block_id": self.block_id,
            "field": self.field,
            "message": self.message,
        }


def _field(loc: tuple[Any, ...] | list[Any]) -> str:
    return ".".join(str(part) for part in loc) or "block"


def block_errors(index: int, block_id: str | None, block: Any) -> list[BlockOpError]:
    """Validate one block alone with the step content rules."""
    try:
        _BLOCK.validate_python(block)
    except ValidationError as exc:
        found = []
        for error in exc.errors(include_url=False):
            loc = list(error["loc"])
            if loc and isinstance(block, dict) and loc[0] == block.get("type"):
                loc = loc[1:]  # the discriminator tag is not a field
            found.append(BlockOpError(index, block_id, _field(loc), error["msg"]))
        return found
    return []


def _changes(before: dict[str, Any] | None, after: dict[str, Any]) -> list[str]:
    old = before or {}
    keys = (set(old) | set(after)) - {"id"}
    return sorted(k for k in keys if old.get(k) != after.get(k))


class ApplyBlockOps:
    """Add, update, delete and move blocks of one draft step in one save."""

    def __init__(self, get_step_draft: GetStepDraft, save: SaveStepDraft) -> None:
        """Store the use cases it composes."""
        self.get_step_draft = get_step_draft
        self.save = save

    async def execute(
        self,
        actor: Actor,
        step_id: UUID,
        ops: list[BlockOp],
        *,
        dry_run: bool = False,
        input_errors: list[BlockOpError] | None = None,
    ) -> dict[str, Any]:
        """Apply the ops; on a version conflict retry once on the new draft.

        `input_errors` are errors the caller already found (for example in the
        tool's own block shape); they are reported with the others.
        """
        try:
            return await self._attempt(actor, step_id, ops, dry_run, input_errors)
        except DraftConflictError:
            return await self._attempt(actor, step_id, ops, dry_run, input_errors)

    async def _attempt(
        self,
        actor: Actor,
        step_id: UUID,
        ops: list[BlockOp],
        dry_run: bool,
        input_errors: list[BlockOpError] | None,
    ) -> dict[str, Any]:
        current = await self.get_step_draft.execute(actor, step_id)
        raw: dict[str, Any] = current.content.model_dump(mode="json")
        errors = list(input_errors or [])
        bad = {e.index for e in errors}
        diff: list[dict[str, Any]] = []
        added: list[tuple[int, str]] = []  # (diff index, placeholder id)
        for index, op in enumerate(ops):
            if index in bad:
                continue
            found = self._apply(index, op, raw, diff, added)
            errors.extend(found)
        content = self._validated(raw, ops, errors)
        result: dict[str, Any] = {
            "applied": False,
            "replayed": False,
            "diff": diff,
            "errors": [e.as_dict() for e in sorted(errors, key=lambda e: e.index)],
            "step_id": str(step_id),
            "lock_version": current.lock_version,
        }
        if errors or dry_run or not ops or content is None:
            return result
        saved = await self.save.execute(
            actor, step_id, content, current.lock_version, via=StepVia.MCP
        )
        ids = [b.id for b in saved.content.blocks]
        _fill_block_ids(raw, ids, diff, added)
        result.update(applied=True, lock_version=saved.lock_version, blocks=len(ids))
        return result

    def _validated(
        self, raw: dict[str, Any], ops: list[BlockOp], errors: list[BlockOpError]
    ) -> StepContent | None:
        """Validate the edited content; add its errors, or return it when clean."""
        if errors:
            return None
        try:
            return StepContent.model_validate(_without_placeholders(raw))
        except ValidationError as exc:
            errors.extend(self._content_errors(exc, raw, ops))
            return None

    def _apply(
        self,
        index: int,
        op: BlockOp,
        raw: dict[str, Any],
        diff: list[dict[str, Any]],
        added: list[tuple[int, str]],
    ) -> list[BlockOpError]:
        blocks: list[dict[str, Any]] = raw.setdefault("blocks", [])
        by_id = {b.get("id"): b for b in blocks}
        if op.op in ("add", "update"):
            return _write_block(index, op, raw, by_id, diff, added)
        if not op.block_id or op.block_id not in by_id:
            return [BlockOpError(index, op.block_id, "block_id", "no such block")]
        kind = by_id[op.block_id].get("type")
        if op.op == "delete":
            raw.update(with_block_removed(raw, op.block_id))
            diff.append(
                {"op": "delete", "block_id": op.block_id, "type": kind, "changes": []}
            )
            return []
        if op.position is None:
            return [BlockOpError(index, op.block_id, "position", "a move needs one")]
        raw.update(with_block_moved(raw, op.block_id, op.position))
        diff.append(
            {
                "op": "move",
                "block_id": op.block_id,
                "type": kind,
                "changes": ["position"],
            }
        )
        return []

    @staticmethod
    def _content_errors(
        exc: ValidationError, raw: dict[str, Any], ops: list[BlockOp]
    ) -> list[BlockOpError]:
        """Map whole-content errors (`blocks.N...`) back to the op that wrote N."""
        found = []
        for error in exc.errors(include_url=False):
            loc = list(error["loc"])
            block_id: str | None = None
            index = len(ops) - 1
            if len(loc) >= 2 and loc[0] == "blocks" and isinstance(loc[1], int):
                block = raw["blocks"][loc[1]]
                block_id = block.get("id") or None
                if block_id and block_id.startswith(_NEW):
                    index, block_id = int(block_id[len(_NEW) :]), None
                else:
                    index = next(
                        (
                            i
                            for i, op in enumerate(ops)
                            if block_id and op.block_id == block_id
                        ),
                        index,
                    )
                tag = len(loc) > 2 and loc[2] == block.get("type")
                loc = loc[3:] if tag else loc[2:]
            found.append(BlockOpError(index, block_id, _field(loc), error["msg"]))
        return found


def _fill_block_ids(
    raw: dict[str, Any],
    ids: list[str],
    diff: list[dict[str, Any]],
    added: list[tuple[int, str]],
) -> None:
    """Replace the placeholder ids of added blocks in the diff with saved ids."""
    positions = {b.get("id"): i for i, b in enumerate(raw["blocks"])}
    for diff_index, placeholder in added:
        position = positions.get(placeholder)
        if position is not None and position < len(ids):
            diff[diff_index]["block_id"] = ids[position]


def _write_block(
    index: int,
    op: BlockOp,
    raw: dict[str, Any],
    by_id: dict[Any, dict[str, Any]],
    diff: list[dict[str, Any]],
    added: list[tuple[int, str]],
) -> list[BlockOpError]:
    """Apply an `add` or `update` op to `raw`, recording it in `diff`."""
    if op.block is None:
        return [BlockOpError(index, op.block_id, "block", "a block is needed")]
    target = op.block_id or (op.block.get("id") or None)
    found = block_errors(index, target, op.block)
    if found:
        return found
    if op.op == "add" and target not in by_id:
        if op.position is not None and op.position > len(raw["blocks"]):
            return [
                BlockOpError(index, None, "position", "the position is past the end")
            ]
        placeholder = f"{_NEW}{index}"
        raw.update(
            with_block_appended(raw, {**op.block, "id": placeholder}, op.position)
        )
        added.append((len(diff), placeholder))
        diff.append(
            {
                "op": "add",
                "block_id": None,
                "type": op.block.get("type"),
                "changes": _changes(None, op.block),
            }
        )
        return []
    if target not in by_id:
        return [BlockOpError(index, target, "block_id", "no such block")]
    before = by_id[target]
    raw.update(with_block_replaced(raw, str(target), op.block))
    if op.position is not None:
        raw.update(with_block_moved(raw, str(target), op.position))
    diff.append(
        {
            "op": "update",
            "block_id": target,
            "type": op.block.get("type"),
            "changes": _changes(before, op.block),
        }
    )
    return []
