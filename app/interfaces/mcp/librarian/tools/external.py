"""UniLibrary tools: live search, pin into the catalogue, and the administration.

Each tool calls the use case of the matching `/v1/library/external/unilibrary` or
`/v1/admin/library/unilibrary` route with the caller as actor. The tools only call
those use cases: the on/off flag stays as configured and no request header is set.
"""

from typing import Annotated, Any, Literal
from uuid import UUID

from app.interfaces.http.v1.library.external.schemas_external import (
    FeedName,
    FieldMapEntrySchema,
    MaxItems,
    UniLibraryAccessFilter,
)
from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import SEARCH_LIMIT, WRITE_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.librarian.tools.moderation import (
    ADMIN_ONLY,
    _iso,
    _s,
    card_json,
)
from app.interfaces.mcp.library.tools.common import lazy_library
from app.interfaces.mcp.toolkit import ToolKit
from app.interfaces.mcp.untrusted import mark_untrusted
from app.modules.library.application.external.search_external import SearchQuery
from app.modules.library.domain.external_feed import FeedAction, FeedParams

from pydantic import Field

READ = "catalogue:read"
WRITE = "external:write"

ExternalId = Annotated[
    str,
    Field(max_length=40, description="UniLibrary record id (from search_external)."),
]
Category = Annotated[
    Literal[1, 2, 3, 4],
    Field(description="Record category (external.category of the card)."),
]
FeedId = Annotated[UUID, Field(description="Feed id (from list_feeds).")]

_CARD_UNTRUSTED = ("title", "author_label")


def _feed(feed: Any) -> dict[str, Any]:  # noqa: ANN401 - Feed
    return {
        "id": str(feed.id),
        "name": feed.name,
        "enabled": feed.enabled,
        "params": feed.params.model_dump(mode="json"),
        "max_items": feed.max_items,
        "estimate": feed.estimate,
        "last_run_at": _iso(feed.last_run_at),
        "last_status": feed.last_status,
        "last_count": feed.last_count,
    }


def _entries(entries: Any) -> list[dict[str, Any]]:  # noqa: ANN401 - tuple of entries
    return [{"id": e.id, "name": e.name} for e in entries]


def register(kit: ToolKit) -> None:  # noqa: C901
    """Register the UniLibrary tools."""
    lib = lazy_library(kit)

    @kit.tool(READ, limit=SEARCH_LIMIT, log=LogSpec(keep=("access", "page")))
    async def search_external(
        query: Annotated[str | None, Field(max_length=200)] = None,
        subject_id: Annotated[
            UUID | None, Field(description="A lyceum subject (maps to a field).")
        ] = None,
        field_id: Annotated[int | None, Field(gt=0)] = None,
        type_id: Annotated[int | None, Field(gt=0)] = None,
        language: Annotated[str | None, Field(max_length=20)] = None,
        access: Annotated[
            UniLibraryAccessFilter, Field(description="Access class filter.")
        ] = UniLibraryAccessFilter.ANY,
        page: Annotated[int, Field(ge=1, le=1000)] = 1,
    ) -> dict[str, Any]:
        """Search UniLibrary live: cards that are not stored. Fails while it is off.

        Filter ids come from get_external_taxonomies.
        """
        result = await lib.external.search.execute(
            current_actor(),
            SearchQuery(
                q=query,
                subject_id=subject_id,
                field_id=field_id,
                type_id=type_id,
                language=language,
                access=access.to_domain(),
                page=page,
                accept_language=None,
            ),
        )
        data = {
            "items": [card_json(kit, card) for card in result.items],
            "page": result.page,
            "total": result.total,
            "stale": result.stale,
        }
        return mark_untrusted(data, *(f"items[].{f}" for f in _CARD_UNTRUSTED))

    @kit.tool(READ)
    async def get_external_card(
        external_id: ExternalId, category: Category = 1
    ) -> dict[str, Any]:
        """The card of one UniLibrary record; the stored card when it is pinned."""
        card = await lib.external.get_card.execute(
            current_actor(), external_id, category=category, accept_language=None
        )
        return mark_untrusted(
            card_json(kit, card), *_CARD_UNTRUSTED, "external.external_url"
        )

    @kit.tool(READ)
    async def get_external_taxonomies() -> dict[str, Any]:
        """Types, fields, languages and access options for search_external."""
        view = await lib.external.get_taxonomies.execute(current_actor(), None)
        return {
            "enabled": view.enabled,
            "types": _entries(view.types),
            "fields": _entries(view.fields),
            "languages": _entries(view.languages),
            "access": [{"id": a.id, "name": a.name} for a in view.access],
        }

    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=True,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("category",)),
    )
    async def pin_external(
        external_id: ExternalId, category: Category = 1
    ) -> dict[str, Any]:
        """Import a UniLibrary record into the catalogue as a stored card.

        Pinning a record again returns the same card (created=false).
        """
        result = await lib.external.pin.execute(
            current_actor(), external_id, category=category, accept_language=None
        )
        data = {"created": result.created, "item": card_json(kit, result.card)}
        return mark_untrusted(
            data, *(f"item.{f}" for f in _CARD_UNTRUSTED), "item.external.external_url"
        )

    # - - - Administration (administrators only) - - -

    @kit.tool(READ, roles=ADMIN_ONLY)
    async def get_unilibrary_settings() -> dict[str, Any]:
        """The effective UniLibrary switches (override, else environment)."""
        flags = await lib.external.get_settings.execute(current_actor())
        return {"enabled": flags.enabled, "anonymous_cards": flags.anonymous_cards}

    @kit.tool(
        WRITE,
        read_only=False,
        limit=WRITE_LIMIT,
        roles=ADMIN_ONLY,
        log=LogSpec(keep=("enabled", "anonymous_cards")),
    )
    async def put_unilibrary_settings(
        enabled: Annotated[bool, Field(description="UniLibrary on or off.")],
        anonymous_cards: Annotated[
            bool,
            Field(description="Show record cards to visitors who are not signed in."),
        ],
    ) -> dict[str, Any]:
        """Switch UniLibrary on or off at runtime and set anonymous card access."""
        flags = await lib.external.put_settings.execute(
            current_actor(), enabled=enabled, anonymous_cards=anonymous_cards
        )
        return {"enabled": flags.enabled, "anonymous_cards": flags.anonymous_cards}

    @kit.tool(READ, roles=ADMIN_ONLY)
    async def list_feeds() -> dict[str, Any]:
        """All UniLibrary feeds (stored slices of the catalogue)."""
        feeds = await lib.external.list_feeds.execute(current_actor())
        return mark_untrusted({"feeds": [_feed(f) for f in feeds]}, "feeds[].name")

    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        roles=ADMIN_ONLY,
        log=LogSpec(),
    )
    async def create_feed(
        name: FeedName,
        params: Annotated[
            FeedParams, Field(description="Which records the feed covers.")
        ],
        max_items: MaxItems,
    ) -> dict[str, Any]:
        """Store a new feed; it starts disabled (use run_feed_action to enable)."""
        feed = await lib.external.create_feed.execute(
            current_actor(), name=name, params=params, max_items=max_items
        )
        return mark_untrusted(_feed(feed), "name")

    @kit.tool(
        WRITE, read_only=False, limit=WRITE_LIMIT, roles=ADMIN_ONLY, log=LogSpec()
    )
    async def update_feed(
        feed_id: FeedId,
        name: FeedName | None = None,
        params: FeedParams | None = None,
        max_items: MaxItems | None = None,
    ) -> dict[str, Any]:
        """Change the sent fields of a feed; the other fields stay."""
        feed = await lib.external.update_feed.execute(
            current_actor(), feed_id, name=name, params=params, max_items=max_items
        )
        return mark_untrusted(_feed(feed), "name")

    @kit.tool(
        WRITE,
        read_only=False,
        destructive=True,
        limit=WRITE_LIMIT,
        roles=ADMIN_ONLY,
        log=LogSpec(),
    )
    async def delete_feed(feed_id: FeedId) -> dict[str, Any]:
        """Remove a feed."""
        await lib.external.delete_feed.execute(current_actor(), feed_id)
        return {"feed_id": str(feed_id), "deleted": True}

    @kit.tool(
        WRITE,
        read_only=False,
        limit=WRITE_LIMIT,
        roles=ADMIN_ONLY,
        log=LogSpec(keep=("action",)),
    )
    async def run_feed_action(
        feed_id: FeedId,
        action: Annotated[
            FeedAction,
            Field(description="enable or disable; dry-run and run are refused (409)."),
        ],
    ) -> dict[str, Any]:
        """Enable or disable a feed. A sync is not built: dry-run and run fail."""
        feed = await lib.external.run_feed_action.execute(
            current_actor(), feed_id, action
        )
        return mark_untrusted(_feed(feed), "name")

    @kit.tool(READ, roles=ADMIN_ONLY)
    async def get_field_map() -> dict[str, Any]:
        """Which UniLibrary field is which lyceum subject."""
        entries = await lib.external.get_field_map.execute(current_actor())
        return {
            "entries": [
                {
                    "subject_id": str(e.subject_id),
                    "external_field_id": e.external_field_id,
                }
                for e in entries
            ]
        }

    @kit.tool(
        WRITE,
        read_only=False,
        destructive=True,
        limit=WRITE_LIMIT,
        roles=ADMIN_ONLY,
        log=LogSpec(),
    )
    async def put_field_map(
        entries: Annotated[
            list[FieldMapEntrySchema],
            Field(
                max_length=500, description="The whole map: it replaces the old one."
            ),
        ],
    ) -> dict[str, Any]:
        """Replace the whole subject-to-field map."""
        stored = await lib.external.put_field_map.execute(
            current_actor(), [e.to_entity() for e in entries]
        )
        return {
            "entries": [
                {
                    "subject_id": str(e.subject_id),
                    "external_field_id": e.external_field_id,
                }
                for e in stored
            ]
        }

    @kit.tool(READ, roles=ADMIN_ONLY)
    async def get_unilibrary_status() -> dict[str, Any]:
        """Breaker state, last calls, cache counters and hidden records."""
        view = await lib.external.get_status.execute(current_actor(), None)
        data = {
            "breaker": _s(view.breaker),
            "last_calls": [
                {"at": _iso(c.at), "ok": c.ok, "ms": c.ms, "path": c.path}
                for c in view.last_calls
            ],
            "cache": {
                "hits": view.cache.hits,
                "misses": view.cache.misses,
                "stale_served": view.cache.stale_served,
            },
            "hidden_records": [card_json(kit, c) for c in view.hidden_records],
        }
        return mark_untrusted(
            data,
            *(f"hidden_records[].{f}" for f in _CARD_UNTRUSTED),
            "hidden_records[].external.external_url",
        )
