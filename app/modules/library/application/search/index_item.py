"""Indexing of items for search by meaning, and the backfill of old items."""

from collections.abc import Callable
from uuid import UUID

from app.modules.library.application.catalogue.common import require_librarian
from app.modules.library.domain.enums import ItemKind, TextStatus
from app.modules.library.domain.semantic import item_chunks, metadata_text
from app.modules.library.ports.directories import AcademicDirectory
from app.modules.library.ports.semantic_index import SemanticIndexRepository
from app.modules.library.ports.unit_of_work import UowFactory
from app.shared.actor import Actor
from app.shared.contracts.ai import AiProviderError
from app.shared.contracts.embeddings import EmbeddingIndex, TextToEmbed
from app.shared.tasks import TaskKicker

import structlog

log = structlog.get_logger(__name__)

EmbeddingsProvider = Callable[[], EmbeddingIndex | None]
"""Late-bound: the index is built after the module (None: search by meaning is off)."""

INDEX_TASK = "library.index_item_semantics"
BACKFILL_TASK = "library.backfill_semantic_index"
BATCH = 100
SUBJECT_LOCALE = "ru"


class IndexItemSemantics:
    """Chunks an item (metadata and page text) and embeds the chunks.

    Every caller (file processing, reindex, backfill) may repeat it: equal texts keep
    their vectors, so a repeat costs nothing.
    """

    def __init__(
        self,
        *,
        uow_factory: UowFactory,
        repository: SemanticIndexRepository,
        academic: AcademicDirectory,
        embeddings: EmbeddingsProvider,
    ) -> None:
        """Store the collaborators."""
        self.uow_factory = uow_factory
        self.repository = repository
        self.academic = academic
        self.embeddings = embeddings

    async def execute(self, item_id: UUID) -> int:
        """How many chunks the item has now; 0 when search by meaning is off."""
        index = self.embeddings()
        if index is None:
            return 0
        async with self.uow_factory() as uow:
            item = await uow.items.get(item_id)
            if item is None:
                return 0
            tags = (await uow.labels.item_tags([item_id])).get(item_id, [])
            links = (await uow.items.subject_links([item_id])).get(item_id, [])
            pages: list[tuple[int, str]] = []
            stored = item.primary_file
            if (
                item.kind is not ItemKind.EXTERNAL
                and stored is not None
                and stored.text_status is TextStatus.READY
            ):
                total = await uow.pages.count(item_id, stored.file_id)
                if total:
                    found = await uow.pages.pages(item_id, stored.file_id, 1, total)
                    pages = [(p.page, p.text) for p in found]
        names = await self.academic.subject_names(
            [link.subject_id for link in links], SUBJECT_LOCALE
        )
        chunks = item_chunks(metadata_text(item, tags, list(names.values())), pages)
        await self.repository.replace(item_id, chunks)
        try:
            await index.ensure([TextToEmbed(c.content_hash, c.text) for c in chunks])
        except AiProviderError as error:
            log.warning("library_embed_failed", item_id=str(item_id), error=repr(error))
        return len(chunks)


class BackfillSemanticIndex:
    """Starts an index task for every item that is new, changed or lacks vectors."""

    def __init__(
        self,
        *,
        repository: SemanticIndexRepository,
        kicker: TaskKicker,
        embeddings: EmbeddingsProvider,
    ) -> None:
        """Store the collaborators."""
        self.repository = repository
        self.kicker = kicker
        self.embeddings = embeddings

    async def request(self, actor: Actor) -> None:
        """A librarian starts the job in the background."""
        require_librarian(actor)
        await self.kicker.kick(BACKFILL_TASK)

    async def execute(self, *, limit: int = 1000) -> int:
        """Kick an index task for at most `limit` stale items; how many were kicked."""
        index = self.embeddings()
        if index is None:
            return 0
        kicked = 0
        after: UUID | None = None
        while kicked < limit:
            ids = await self.repository.stale_items(
                index.model, after=after, limit=min(BATCH, limit - kicked)
            )
            if not ids:
                break
            for item_id in ids:
                await self.kicker.kick(INDEX_TASK, item_id=str(item_id))
            kicked += len(ids)
            after = ids[-1]
        return kicked
