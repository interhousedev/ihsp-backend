"""Search by meaning: the texts of an item that get a vector.

An item gives one metadata chunk (title, authors, description, subjects, tags) and,
when its text is ready, chunks of its pages. Each chunk is keyed by the sha256 of its
text, so the vectors module embeds equal texts once (`vectors.embeddings`).
"""

import hashlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from app.modules.library.domain.entities import Item

CHUNK_CHARS = 1000
MIN_CHUNK_CHARS = 40
MAX_CHUNKS_PER_ITEM = 400
SNIPPET_CHARS = 300


@dataclass(frozen=True, slots=True)
class Chunk:
    """A text of an item with a vector; `page` None is the metadata chunk."""

    ordinal: int
    page: int | None
    text: str
    content_hash: str


@dataclass(frozen=True, slots=True)
class ChunkHit:
    """A chunk near the question; `score` is the cosine similarity."""

    item_id: UUID
    page: int | None
    text: str
    score: float


def text_hash(text: str) -> str:
    """The sha256 of the text, 64 hex characters (the vectors module's key)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def metadata_text(item: Item, tags: Sequence[str], subjects: Sequence[str]) -> str:
    """Title, subtitle, authors, description, subjects and tags as one text."""
    titles = [item.title, item.subtitle, *item.title_alt.values()]
    parts = [
        " / ".join(dict.fromkeys(t for t in (_clean(x) for x in titles) if t)),
        _clean(", ".join(item.authors)),
        _clean(item.description),
        _clean(", ".join(subjects)),
        _clean(", ".join(tags)),
    ]
    return "\n".join(part for part in parts if part)


def split_page(text: str) -> list[str]:
    """The page text in pieces of at most 1000 characters, cut at words."""
    clean = _clean(text)
    pieces: list[str] = []
    while clean:
        if len(clean) <= CHUNK_CHARS:
            pieces.append(clean)
            break
        cut = clean[:CHUNK_CHARS].rsplit(" ", 1)[0] or clean[:CHUNK_CHARS]
        pieces.append(cut)
        clean = clean[len(cut) :].lstrip()
    return [piece for piece in pieces if len(piece) >= MIN_CHUNK_CHARS]


def item_chunks(metadata: str, pages: Iterable[tuple[int, str]]) -> list[Chunk]:
    """The metadata chunk, then page chunks; at most 400 per item."""
    chunks: list[Chunk] = []
    if metadata:
        chunks.append(Chunk(0, None, metadata, text_hash(metadata)))
    for page, text in pages:
        for piece in split_page(text):
            if len(chunks) >= MAX_CHUNKS_PER_ITEM:
                return chunks
            chunks.append(Chunk(len(chunks), page, piece, text_hash(piece)))
    return chunks


def snippet(text: str) -> str:
    """The first 300 characters of a chunk, cut at a word."""
    if len(text) <= SNIPPET_CHARS:
        return text
    cut = text[:SNIPPET_CHARS].rsplit(" ", 1)[0] or text[:SNIPPET_CHARS]
    return f"{cut}…"
