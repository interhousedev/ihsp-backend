"""LMS Course tool `list_block_types`."""

from typing import Any, get_args

from app.interfaces.mcp.toolkit import ToolKit
from app.modules.lms.domain.embed_providers import PROVIDERS
from app.modules.lms.domain.runtimes import RUNTIMES
from app.shared.contracts.lms_blocks import AUTHOR_BLOCK_MODELS, ValidateFormat
from app.shared.lms_scopes import COURSES_READ

from pydantic import BaseModel

SCOPE = COURSES_READ


def _compact(node: Any) -> Any:  # noqa: ANN401
    """Drop the `title` keywords of a JSON schema; field names stay."""
    if isinstance(node, list):
        return [_compact(item) for item in node]
    if not isinstance(node, dict):
        return node
    result: dict[str, Any] = {}
    for key, value in node.items():
        if key == "title":
            continue
        if key in ("properties", "$defs"):
            result[key] = {name: _compact(sub) for name, sub in value.items()}
        else:
            result[key] = _compact(value)
    return result


def describe_block_type(model: type[BaseModel]) -> dict[str, Any]:
    """Return one block type: description, field schema, an example and notes."""
    schema = _compact(model.model_json_schema())
    description = " ".join((model.__doc__ or "").split())
    schema.pop("description", None)
    catalog: dict[str, Any] = getattr(model, "catalog", {})
    return {
        "type": model.model_fields["type"].default,
        "description": description,
        "schema": schema,
        "example": catalog["examples"][0],
        "notes": catalog.get("notes", ""),
    }


def describe_runtimes() -> list[dict[str, Any]]:
    """Return the code block runtimes: key, label, pilot and grading support."""
    formats = list(get_args(ValidateFormat))
    return [
        {
            "key": profile.id,
            "label": profile.labels["en"],
            "pilot": profile.pilot,
            "isolated_grading": profile.isolated,
            **({"validate_formats": formats} if profile.id == "validate" else {}),
        }
        for profile in RUNTIMES.values()
    ]


def describe_embed_providers() -> dict[str, Any]:
    """Return the approved embed providers of the HTML block (source="embed")."""
    providers: dict[str, dict[str, Any]] = {}
    for provider in PROVIDERS:
        entry = providers.setdefault(
            provider.id,
            {
                "id": provider.id,
                "label": provider.label,
                "frame_origin": provider.frame_origin,
                "hosts": set(),
                "url_patterns": [],
            },
        )
        entry["hosts"] |= provider.hosts
        entry["url_patterns"].extend(provider.url_patterns)
    return {
        "providers": [
            {**entry, "hosts": sorted(entry["hosts"])} for entry in providers.values()
        ],
        "note": (
            "These providers are always approved; administrators may approve more "
            "https sites (GET /v1/lms/embed-origins), and a text block may hold "
            '<iframe src="https://...">. A frame of a site not approved is shown '
            "as a link. A Scratch project embeds its player; the Scratch editor "
            "refuses framing (X-Frame-Options), so it is a link: use the TurboWarp "
            "editor (https://turbowarp.org/editor or /<id>/editor) to frame one."
        ),
    }


def register(kit: ToolKit) -> None:
    """Register `list_block_types`."""

    @kit.tool(SCOPE)
    async def list_block_types() -> dict[str, Any]:
        """List every kind of block a step can hold, with its fields and an example.

        Call this before add_block, update_block, build_course or update_step: it
        tells which block types exist (text, video, test, flash cards, H5P,
        interactive video, exam, code, HTML widget, AI review, and more), what
        fields each one takes, and what to prepare first (for example a file id).
        Send the block as the `block` argument with its `type` set. `runtimes`
        lists the code block runtimes (pilot, server grading, validate formats);
        `embed_providers` lists what an HTML embed block may frame. An uploaded
        HTML widget (`html`, source=upload) and an H5P package (`h5p`, H5P
        interactive videos included) need a package_id: upload the file with
        upload_asset(kind='html_widget' or 'h5p') and add the `block` it returns.
        """
        return {
            "block_types": [describe_block_type(m) for m in AUTHOR_BLOCK_MODELS],
            "runtimes": describe_runtimes(),
            "embed_providers": describe_embed_providers(),
        }
