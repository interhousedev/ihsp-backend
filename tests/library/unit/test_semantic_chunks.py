"""Chunks of an item for search by meaning."""

from app.modules.library.domain.semantic import (
    MAX_CHUNKS_PER_ITEM,
    item_chunks,
    snippet,
    split_page,
    text_hash,
)


def test_metadata_chunk_first_then_pages() -> None:
    chunks = item_chunks("Title\nAuthor", [(1, "word " * 30), (2, "short")])
    assert [c.page for c in chunks] == [None, 1]
    assert chunks[0].content_hash == text_hash("Title\nAuthor")
    assert [c.ordinal for c in chunks] == [0, 1]


def test_long_page_splits_at_words_and_caps() -> None:
    pieces = split_page("abcdefghij " * 300)
    assert all(len(p) <= 1000 for p in pieces) and len(pieces) == 4
    many = item_chunks("m", [(n, "word " * 30) for n in range(1, 1000)])
    assert len(many) == MAX_CHUNKS_PER_ITEM


def test_snippet_cuts() -> None:
    assert snippet("a " * 400).endswith("…")
