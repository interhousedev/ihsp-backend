"""Librarian moderation tools: the queue, decisions, reports, suggestions, sanctions.

Each tool calls the use case of the matching `/v1/manage/library` or
`/v1/admin/library` route with the caller as actor, so the rules are the ones of the
librarian pages.
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from app.interfaces.http.v1.library.materials.handlers.review_item import (
    ACTIONS,
    ModerationAction,
)
from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import SEARCH_LIMIT, WRITE_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.library.tools.common import lazy_library
from app.interfaces.mcp.toolkit import ToolKit
from app.interfaces.mcp.untrusted import mark_untrusted, safe_external_url
from app.modules.library.application.locale import resolve_locale
from app.modules.library.application.materials.views import QueueTab
from app.modules.library.domain.enums import SanctionKind
from app.modules.library.domain.material_flow import ResolveAction
from app.shared.actor import Role

from pydantic import Field

READ = "catalogue:read"
WRITE = "moderation:write"
ADMIN_ONLY = frozenset({Role.ADMIN})

ItemId = Annotated[UUID, Field(description="Library item id (from list_queue).")]
SuggestionId = Annotated[UUID, Field(description="Suggestion id (from list_queue).")]


def _s(value: Any) -> str | None:  # noqa: ANN401 - enum or str
    return None if value is None else str(getattr(value, "value", value))


def card_json(kit: ToolKit, card: Any) -> dict[str, Any]:  # noqa: ANN401 - ItemCardView
    """A compact card; stored items carry a link, UniLibrary records a safe URL."""
    result: dict[str, Any] = {
        "id": None if card.id is None else str(card.id),
        "kind": _s(card.kind),
        "type": _s(card.type),
        "title": card.title,
        "author_label": card.author_label,
        "language": _s(card.language),
        "year_published": card.year_published,
        "page_count": card.page_count,
        "has_text": card.has_text,
    }
    if card.id is not None:
        result["links"] = kit.deps.web_links.library_item(card.id)
    external = getattr(card, "external", None)
    if external is not None:
        result["external"] = {
            "external_id": external.external_id,
            "category": external.category,
            "access": _s(external.access),
            "gone": external.gone,
            "external_url": safe_external_url(external.view_url),
        }
    return result


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _sanction(s: Any) -> dict[str, Any]:  # noqa: ANN401 - Sanction
    return {
        "id": str(s.id),
        "user_id": str(s.user_id),
        "kind": _s(s.kind),
        "until": _iso(s.until),
        "reason": s.reason,
        "item_id": None if s.item_id is None else str(s.item_id),
        "created_at": _iso(s.created_at),
    }


def _queue_row(kit: ToolKit, row: Any) -> dict[str, Any]:  # noqa: ANN401 - QueueRowView
    result: dict[str, Any] = {
        "item": card_json(kit, row.item),
        "kind": _s(row.kind),
        "scan_findings": list(row.findings),
        "reports": [{"reason": _s(r.reason), "count": r.count} for r in row.reports],
        "submitted_at": _iso(row.submitted_at),
    }
    if row.uploader is not None:
        result["uploader"] = {
            "name": row.uploader.name,
            "cohort": row.uploader.cohort,
            "role": row.uploader.role,
        }
    if row.report_ids is not None:
        result["report_ids"] = [str(i) for i in row.report_ids]
    if row.suggestion is not None:
        s = row.suggestion
        result["suggestion"] = {
            "id": str(s.id),
            "title": s.title,
            "url": s.url,
            "note": s.note,
            "user_name": s.user_name,
            "book": s.details,
        }
    return result


def register(kit: ToolKit) -> None:  # noqa: C901
    """Register the librarian moderation tools."""
    lib = lazy_library(kit)

    @kit.tool(READ, limit=SEARCH_LIMIT, log=LogSpec(keep=("tab", "limit")))
    async def list_queue(
        tab: Annotated[QueueTab, Field(description="Which queue tab.")],
        cursor: Annotated[
            str | None, Field(max_length=500, description="next_cursor of the page.")
        ] = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
    ) -> dict[str, Any]:
        """One tab of the moderation queue, oldest first; pages by cursor."""
        actor = current_actor()
        locale = await resolve_locale(lib.core.identity, actor, None)
        page = await lib.materials.list_queue.execute(
            actor, tab, cursor=cursor, limit=limit, locale=locale
        )
        result = {
            "rows": [_queue_row(kit, row) for row in page.items],
            "next_cursor": page.next_cursor,
        }
        return mark_untrusted(
            result,
            "rows[].item.title",
            "rows[].item.author_label",
            "rows[].uploader.name",
            "rows[].suggestion.title",
            "rows[].suggestion.url",
            "rows[].suggestion.note",
            "rows[].suggestion.user_name",
        )

    @kit.tool(
        WRITE, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def review_item(
        item_id: ItemId,
        action: Annotated[
            ModerationAction, Field(description="The decision to apply.")
        ],
        reason: Annotated[
            str | None,
            Field(
                max_length=40,
                description="Reason code; required except for approve.",
            ),
        ] = None,
        note: Annotated[
            str | None, Field(max_length=2000, description="Free note to the author.")
        ] = None,
    ) -> dict[str, Any]:
        """Decide an uploaded item.

        Approve, request-changes, reject, hold, restore or unpublish. Your own items
        are refused.
        """
        actor = current_actor()
        locale = await resolve_locale(lib.core.identity, actor, None)
        view = await lib.materials.review_item.execute(
            actor, item_id, ACTIONS[action], reason=reason, note=note, locale=locale
        )
        result = {
            "id": str(view.card.id),
            "title": view.card.title,
            "status": _s(view.status),
            "status_reason": _s(view.status_reason),
            "links": kit.deps.web_links.library_item(view.card.id),
        }
        return mark_untrusted(result, "title")

    @kit.tool(
        WRITE, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def resolve_report(
        report_id: Annotated[
            UUID, Field(description="Report id (report_ids of a row).")
        ],
        action: Annotated[
            ResolveAction,
            Field(description="Applies to every open report of the same item."),
        ],
    ) -> dict[str, Any]:
        """Decide every open report of the item the report belongs to."""
        await lib.materials.resolve_report.execute(current_actor(), report_id, action)
        return {"report_id": str(report_id), "action": action.value, "resolved": True}

    @kit.tool(READ)
    async def get_suggestion(suggestion_id: SuggestionId) -> dict[str, Any]:
        """One book suggestion with the form and the file the suggester sent."""
        found = await lib.materials.get_suggestion.execute(
            current_actor(), suggestion_id
        )
        ref = await lib.core.files.get(found.file_id) if found.file_id else None
        result = {
            "id": str(found.id),
            "title": found.title,
            "url": found.url,
            "note": found.note,
            "status": _s(found.status),
            "book": found.details or None,
            "file": (
                None
                if ref is None
                else {
                    "id": str(ref.id),
                    "name": ref.name,
                    "content_type": ref.content_type,
                    "byte_size": ref.byte_size,
                }
            ),
            "reason": found.reason,
            "item_id": None if found.item_id is None else str(found.item_id),
            "created_at": _iso(found.created_at),
        }
        return mark_untrusted(
            result, "title", "url", "note", "reason", "file.name", "book"
        )

    @kit.tool(WRITE, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def approve_suggestion(
        suggestion_id: SuggestionId,
        item_id: Annotated[
            UUID,
            Field(description="The book saved from the suggestion (create_book)."),
        ],
    ) -> dict[str, Any]:
        """Link the saved book to the suggestion, hand over its file, notify."""
        await lib.materials.approve_suggestion.execute(
            current_actor(), suggestion_id, item_id=item_id
        )
        return {
            "suggestion_id": str(suggestion_id),
            "item_id": str(item_id),
            "approved": True,
            "links": kit.deps.web_links.library_item(item_id),
        }

    @kit.tool(
        WRITE, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def decide_suggestion(
        suggestion_id: SuggestionId,
        decision: Annotated[
            Literal["accept", "decline"], Field(description="accept or decline.")
        ],
        reason: Annotated[
            str | None,
            Field(max_length=1000, description="Why; shown to the suggester."),
        ] = None,
    ) -> dict[str, Any]:
        """Accept or decline a book suggestion; a decline may say why."""
        await lib.materials.decide_suggestion.execute(
            current_actor(),
            suggestion_id,
            accept=decision == "accept",
            reason=reason,
        )
        return {"suggestion_id": str(suggestion_id), "decision": decision}

    @kit.tool(
        READ,
        limit=SEARCH_LIMIT,
        roles=ADMIN_ONLY,
        log=LogSpec(),
    )
    async def list_sanctions(
        user_id: Annotated[
            UUID | None, Field(description="Only this user's sanctions.")
        ] = None,
    ) -> dict[str, Any]:
        """Warnings and upload bans, newest first (administrators only)."""
        sanctions = await lib.materials.list_sanctions.execute(
            current_actor(), user_id=user_id
        )
        result = {"sanctions": [_sanction(s) for s in sanctions]}
        return mark_untrusted(result, "sanctions[].reason")

    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        roles=ADMIN_ONLY,
        log=LogSpec(keep=("kind",)),
    )
    async def create_sanction(
        user_id: Annotated[UUID, Field(description="The user to sanction.")],
        kind: Annotated[SanctionKind, Field(description="warning or upload_ban.")],
        reason: Annotated[str, Field(min_length=1, max_length=2000)],
        until: Annotated[
            datetime | None,
            Field(description="End of an upload ban; empty means forever."),
        ] = None,
    ) -> dict[str, Any]:
        """Warn a user or ban them from uploading (administrators only)."""
        sanction = await lib.materials.create_sanction.execute(
            current_actor(), user_id=user_id, kind=kind, until=until, reason=reason
        )
        return mark_untrusted(_sanction(sanction), "reason")
