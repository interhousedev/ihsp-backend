"""Uploaded images inside text-block HTML become short-lived download URLs.

The editor stores an uploaded image as ``<img src="/files/<id>">``; no route serves
that path. Saving a step checks each image not already an image in the draft
(``StepDraftWriter``: the file must be uploaded by course staff, even when its id
is already recorded as a link) and records it in the step's ``file_ids``, which
publishing copies to the revision. Every view that shows a text block (learner,
guest, draft preview, diff) then swaps the image for a presigned URL, like the
video and caption URLs, after the render cache (a signed URL is never cached).
Only ids in the step's or revision's ``file_ids`` are signed; any other reference
(unrecorded, confidential, missing or unscanned) loses its ``<img>``.
"""

import html
import re
from collections.abc import Collection, Iterable
from typing import Any, Final
from uuid import UUID

from app.shared.base_error import BaseError
from app.shared.contracts.files import FilesApi

IMAGE_URL_SECONDS: Final = 900

_IMG: Final = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_FILE_SRC: Final = re.compile(
    r'(\ssrc=")/(?:v1/)?files/([0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})"'
)


def _file_id(tag: str) -> UUID | None:
    """Return the file an ``<img>`` tag points at, if it is one of ours."""
    match = _FILE_SRC.search(tag)
    return UUID(match.group(2)) if match else None


def _is_text(block: Any) -> bool:  # noqa: ANN401
    """Tell whether a block view, model or dict is a text block."""
    kind = block.get("type") if isinstance(block, dict) else block.type
    return bool(kind == "text")


def _html(block: Any) -> str:  # noqa: ANN401
    """Return the HTML of a text block view, model or dict."""
    return str(block.get("html", "") if isinstance(block, dict) else block.html)


def image_file_ids(blocks: Iterable[Any]) -> set[UUID]:
    """Return the uploaded images (``/files/<id>``) of the text blocks."""
    return {
        file_id
        for block in blocks
        if _is_text(block)
        for tag in _IMG.findall(_html(block))
        if (file_id := _file_id(tag)) is not None
    }


async def _signed_urls(ids: set[UUID], files: FilesApi) -> dict[UUID, str]:
    """Presign each file that is not confidential and passed its scan."""
    refs = await files.get_many(sorted(ids))
    urls: dict[UUID, str] = {}
    for file_id, ref in refs.items():
        if ref.confidential:
            continue
        try:
            urls[file_id] = await files.download_url(
                file_id, inline=True, ttl_seconds=IMAGE_URL_SECONDS
            )
        except BaseError:
            continue
    return urls


def _rewrite(source: str, urls: dict[UUID, str]) -> str:
    """Point each ``/files/<id>`` image at its URL; drop the ones without one."""

    def tag(match: re.Match[str]) -> str:
        text = match.group(0)
        file_id = _file_id(text)
        if file_id is None:
            return text
        url = urls.get(file_id)
        if url is None:
            return ""
        return _FILE_SRC.sub(
            lambda m: f'{m.group(1)}{html.escape(url, quote=True)}"', text, count=1
        )

    return _IMG.sub(tag, source)


async def resolve_text_images(
    blocks: Iterable[Any], files: FilesApi | None, recorded: Collection[UUID]
) -> None:
    """Rewrite in place the ``html`` of the text blocks (views, models or dicts).

    ``recorded`` is the ``file_ids`` of the step draft or revision shown.
    """
    texts = [block for block in blocks if _is_text(block)]
    ids = image_file_ids(texts)
    if not ids or files is None:
        return
    urls = await _signed_urls(ids & set(recorded), files)
    for block in texts:
        rewritten = _rewrite(_html(block), urls)
        if isinstance(block, dict):
            block["html"] = rewritten
        else:
            block.html = rewritten
