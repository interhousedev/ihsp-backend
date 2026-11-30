"""LMS Course tool `upload_asset`: an image, caption track, file or package.

Images, captions and files go to the files module; `html_widget` and `h5p`
packages go through the same use cases as the editor's POST /v1/preview/html-widgets
and POST /v1/preview/h5p and return the package_id their blocks need.

The bytes come as base64 or from a public https URL. The URL is untrusted input: it
is fetched by `app.shared.safe_fetch` (public addresses only, every redirect checked
again, the body capped while streaming). The file goes through the files module like
a web upload: same extension and content checks, same size limits, the caller owns
it and it counts against the caller's quota.
"""

import hashlib
from typing import Annotated, Any, Final, Literal
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import WRITE_LIMIT
from app.interfaces.mcp.errors import (
    McpInvalidInputError,
    McpUploadDownloadFailedError,
    McpUploadTooLargeError,
    McpUploadUrlNotAllowedError,
)
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.lms.course_scope import ensure_course
from app.interfaces.mcp.lms.durable_once import AuthoringKey, durable_once
from app.interfaces.mcp.toolkit import ToolKit
from app.interfaces.mcp.upload_file import decode_base64
from app.modules.files.domain.policy import (
    LMS_CAPTIONS_MAX_BYTES,
    check_purpose_extension,
    rule_for_name,
)
from app.modules.lms.domain.h5p_package import H5P_MAX_PACKAGE_BYTES
from app.modules.lms.domain.html_widget import WIDGET_MAX_UPLOAD_BYTES
from app.shared.actor import Actor
from app.shared.base_error import BaseError
from app.shared.contracts.files import FilePurpose, FileScope
from app.shared.lms_scopes import MODULES_WRITE
from app.shared.safe_fetch import FetchPolicy, SafeFetcher, any_public_host

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

SCOPE = MODULES_WRITE
URL_TTL_SECONDS: Final = 3600
AssetKind = Literal["image", "caption", "file", "html_widget", "h5p"]
# Package kinds: the limits of the editor's upload routes.
_PACKAGE_MAX_BYTES: Final[dict[str, int]] = {
    "html_widget": WIDGET_MAX_UPLOAD_BYTES,
    "h5p": H5P_MAX_PACKAGE_BYTES,
}
_PURPOSE: Final[dict[str, FilePurpose]] = {
    "image": FilePurpose.LINK,  # as the web step editor uploads lesson images
    "caption": FilePurpose.LMS_CAPTIONS,
    "file": FilePurpose.AI_UPLOAD,
}


def _invalid(reason: str) -> McpInvalidInputError:
    return McpInvalidInputError(params={"reason": reason})


def max_bytes_for(kind: str, file_max_bytes: int) -> int:
    """The web upload limit of the kind (captions: 1 MiB)."""
    if kind == "caption":
        return min(LMS_CAPTIONS_MAX_BYTES, file_max_bytes)
    return file_max_bytes


def check_kind(kind: str, name: str) -> FilePurpose:
    """Return the purpose of the kind; refuse a name that does not fit it."""
    purpose = _PURPOSE[kind]
    try:
        check_purpose_extension(purpose, name)
    except BaseError as exc:
        hint = "captions must be .vtt" if kind == "caption" else "use the right kind"
        raise _invalid(f"{name}: not allowed as {kind} ({hint})") from exc
    rule = rule_for_name(name)
    if rule is None:
        raise _invalid(f"{name}: this file type is not accepted")
    if kind == "image" and not rule.canonical.startswith("image/"):
        raise _invalid(f"{name}: not an image")
    return purpose


def url_fetcher(max_bytes: int) -> SafeFetcher:
    """Fetch https on 443 from any public host; redirects are rechecked; 20 s total."""
    policy = FetchPolicy(
        schemes=frozenset({"https"}),
        ports=frozenset({443}),
        allowed_hosts=any_public_host,
        redirect_policy="revalidate_any",
        mime_allow_list=None,
        max_bytes=max_bytes,
        total_timeout=20.0,
        connect_timeout=5.0,
    )
    return SafeFetcher(
        policy,
        unsafe=lambda details: McpUploadUrlNotAllowedError(support_details=details),
        failed=lambda details: McpUploadDownloadFailedError(support_details=details),
    )


def authoring_services(kit: ToolKit) -> Any:  # noqa: ANN401 - AuthoringServices
    """Return the LMS authoring use cases; refuse when this process has none."""
    if kit.deps.lms_translations is None:
        raise ToolError("Course packages are not available on this server.")
    return kit.deps.lms_translations


def _name_from(path: str) -> str:
    return path.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]


def register(kit: ToolKit) -> None:
    """Register `upload_asset`."""

    @kit.tool(
        SCOPE,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("course_id", "kind")),
    )
    async def upload_asset(
        course_id: Annotated[UUID, Field(description="Course id from list_courses.")],
        kind: Annotated[
            AssetKind,
            Field(
                description=(
                    "image (for image blocks and text), caption (a WebVTT .vtt "
                    "track for video captions), file (a document to attach), "
                    "html_widget (an .html file or a .zip with index.html at its "
                    "root, up to 20 MiB, for an html block with source=upload) or "
                    "h5p (a .h5p package up to 100 MB, for an h5p block; H5P "
                    "interactive videos too)."
                )
            ),
        ],
        url: Annotated[
            str | None,
            Field(description="A public https URL to download the file from."),
        ] = None,
        content_b64: Annotated[
            str | None,
            Field(
                description=(
                    "The file bytes in base64 (up to 5 MiB decoded); use url for "
                    "bigger packages."
                )
            ),
        ] = None,
        filename: Annotated[
            str | None,
            Field(
                max_length=200,
                description=(
                    "File name with extension; required with content_b64 "
                    "(e.g. captions-uz.vtt)."
                ),
            ),
        ] = None,
        idempotency_key: AuthoringKey = None,
    ) -> dict[str, Any]:
        """Upload an asset for a lesson and get its file_id.

        Pass exactly one of `url` and `content_b64` (+ `filename`). The file is
        checked like a web upload: captions must be WebVTT (.vtt starting with
        WEBVTT, up to 1 MiB). Use the file_id in a block: image blocks take
        `file_id`, video captions take {"lang", "label", "file_id"} (see
        set_video_checkpoints). Nothing is published. With `idempotency_key` a
        repeated upload returns the first result and stores nothing new.

        kind=html_widget and kind=h5p return `package_id` and a ready `block`
        instead of a file_id: pass that block to add_block (add a title, height
        or passing score if needed). An H5P interactive video is an .h5p whose
        main_library is H5P.InteractiveVideo; it goes in the same h5p block.
        """
        actor = current_actor()
        if (url is None) == (content_b64 is None):
            raise _invalid("pass exactly one of url and content_b64")

        async def authorize() -> None:
            await ensure_course(kit, actor, course_id)
            await kit.deps.lms_ops.settings(actor, course_id)  # needs edit access

        async def run() -> dict[str, Any]:
            if kind in _PACKAGE_MAX_BYTES:
                return await _store_package(
                    kit, actor, course_id, kind, url, content_b64, filename
                )
            return await _store(kit, actor, kind, url, content_b64, filename)

        content_hash = (
            None
            if content_b64 is None
            else hashlib.sha256(content_b64.encode()).hexdigest()
        )
        arguments = {
            "course_id": course_id,
            "kind": kind,
            "url": url,
            "content_sha256": content_hash,
            "filename": filename,
        }
        return await durable_once(
            kit,
            actor,
            "upload_asset",
            idempotency_key,
            None,
            arguments,
            run,
            authorize=authorize,
        )


async def _store(
    kit: ToolKit,
    actor: Actor,
    kind: str,
    url: str | None,
    content_b64: str | None,
    filename: str | None,
) -> dict[str, Any]:
    """Fetch or decode the bytes, check them like a web upload and store them."""
    limit = max_bytes_for(kind, kit.deps.settings.limits.file_max_bytes)
    name, data = await _read_bytes(url, content_b64, filename, limit)
    purpose = check_kind(kind, name)
    stored = await kit.deps.files.store_bytes(
        owner_id=actor.user_id,
        scope=FileScope.STAFF,
        purpose=purpose,
        name=name,
        data=data,
    )
    try:
        link: str | None = await kit.deps.files.download_url(
            stored.id, ttl_seconds=URL_TTL_SECONDS
        )
    except BaseError:  # the scan is pending: the id is usable, a link is not
        link = None
    return {
        "file_id": str(stored.id),
        "url": link,
        "name": stored.name,
        "size": stored.byte_size,
        "content_type": stored.content_type,
        "status": stored.status,
    }


async def _read_bytes(
    url: str | None, content_b64: str | None, filename: str | None, limit: int
) -> tuple[str, bytes]:
    """Download or decode the bytes and their name; refuse more than `limit`."""
    if url is not None:
        fetched = await url_fetcher(limit).fetch(url)
        name = (filename or "").strip() or _name_from(fetched.path)
        data = fetched.data
    else:
        name, data = decode_base64(content_b64 or "", filename)
    if len(data) > limit:
        raise McpUploadTooLargeError(params={"max_bytes": limit})
    return name, data


async def _store_package(
    kit: ToolKit,
    actor: Actor,
    course_id: UUID,
    kind: str,
    url: str | None,
    content_b64: str | None,
    filename: str | None,
) -> dict[str, Any]:
    """Store an HTML widget or an H5P package like the editor's upload routes."""
    authoring = authoring_services(kit)
    limit = _PACKAGE_MAX_BYTES[kind]
    name, data = await _read_bytes(url, content_b64, filename, limit)
    if kind == "html_widget":
        widget = await authoring.upload_html_widget.execute(
            actor, course_id, data, name
        )
        return {
            "package_id": widget.package_id,
            "file_count": widget.file_count,
            "size": widget.byte_size,
            "block": {
                "type": "html",
                "source": "upload",
                "package_id": widget.package_id,
            },
        }
    h5p = await authoring.upload_h5p.execute(actor, course_id, data)
    return {
        "package_id": h5p.package_id,
        "title": h5p.title,
        "main_library": h5p.main_library,
        "file_count": h5p.files,
        "size": h5p.byte_size,
        "block": {
            "type": "h5p",
            "package_id": h5p.package_id,
            "main_library": h5p.main_library,
            "title": h5p.title,
        },
    }
