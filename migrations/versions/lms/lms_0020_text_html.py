"""Text blocks hold sanitized HTML instead of markdown.

Revision ID: lms_0020_text_html
Revises: lms_0019_content_translations
Create Date: 2026-11-29 22:00:00.000000

Data-only. Every text block of ``lms.course_steps.draft`` and
``lms.step_revisions.content`` that has ``markdown`` and no ``html`` gets ``html``
(markdown converted and sanitized) and loses ``markdown``. Rerunning changes nothing.
The converter and the sanitizer below are frozen copies of ``app.shared`` as of this
revision: a migration must not follow later changes of app code.

The downgrade turns ``html`` back into ``markdown`` with a minimal tag stripper
(paragraphs and line breaks, list items as ``- ``). It is LOSSY: formatting,
links, images, tables and math are reduced to plain text.
"""

import hashlib
import html
import json
import re
from collections.abc import Callable, Sequence
from typing import Any, Final

import nh3
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "lms_0020_text_html"
down_revision: str | Sequence[str] | None = "lms_0019_content_translations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BATCH = 500
# (table, content column, hash column of the row itself)
_TARGETS = (
    ("course_steps", "draft", "draft_hash"),
    ("step_revisions", "content", "content_hash"),
)

_FENCE: Final = re.compile(r"^```")
_HEADING: Final = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET: Final = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
_TABLE_RULE: Final = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_IMAGE: Final = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_LINK: Final = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_BOLD: Final = re.compile(r"\*\*(.+?)\*\*")
_ITALIC: Final = re.compile(r"(?<![\\*])\*(?!\s)(.+?)(?<!\s)\*")
_CODE: Final = re.compile(r"`([^`]+)`")
_UNESCAPE: Final = re.compile(r"\\([\\`*_\[\]|])")

UrlMapper = Callable[[str], str]


def _blocks(markdown: str, url: UrlMapper) -> str:  # noqa: C901
    """Render step markdown as simple, valid HTML for a cartridge page."""
    lines = markdown.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if _FENCE.match(line):
            end = index + 1
            while end < len(lines) and not _FENCE.match(lines[end]):
                end += 1
            code = html.escape("\n".join(lines[index + 1 : end]))
            out.append(f"<pre><code>{code}</code></pre>")
            index = end + 1
            continue
        if not line.strip():
            index += 1
            continue
        heading = _HEADING.match(line)
        if heading:
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline(heading.group(2), url)}</h{level}>")
            index += 1
            continue
        if line.strip() in {"---", "***", "___"}:
            out.append("<hr/>")
            index += 1
            continue
        if line.lstrip().startswith(">"):
            end = index
            quoted: list[str] = []
            while end < len(lines) and lines[end].lstrip().startswith(">"):
                quoted.append(lines[end].lstrip()[1:].removeprefix(" "))
                end += 1
            out.append(
                f"<blockquote>{_blocks(chr(10).join(quoted), url)}</blockquote>"  # noqa: E501
            )
            index = end
            continue
        if line.lstrip().startswith("|") and index + 1 < len(lines):
            if _TABLE_RULE.match(lines[index + 1].strip()):
                index = _table(lines, index, out, url)
                continue
        if _BULLET.match(line):
            index = _list(lines, index, out, url)
            continue
        end = index
        para: list[str] = []
        while end < len(lines) and lines[end].strip() and not _starts_block(lines[end]):
            para.append(lines[end])
            end += 1
        if not para:
            para, end = [line], index + 1
        out.append(f"<p>{_paragraph(para, url)}</p>")
        index = end
    return "\n".join(out)


def _starts_block(line: str) -> bool:
    stripped = line.lstrip()
    return bool(
        _FENCE.match(line)
        or _HEADING.match(line)
        or _BULLET.match(line)
        or stripped.startswith(">")
        or stripped in {"---", "***", "___"}
    )


def _paragraph(lines: list[str], url: UrlMapper) -> str:
    parts = []
    for i, line in enumerate(lines):
        hard = line.endswith("  ") and i < len(lines) - 1
        parts.append(_inline(line.strip(), url) + ("<br/>" if hard else ""))
    return "\n".join(parts)


def _list(  # noqa: C901 - list items, continuations and nesting
    lines: list[str], start: int, out: list[str], url: UrlMapper
) -> int:
    first = _BULLET.match(lines[start])
    assert first is not None  # noqa: S101 - checked by the caller
    indent = len(first.group(1))
    ordered = first.group(2)[0].isdigit()
    items: list[list[str]] = []
    index = start
    while index < len(lines):
        line = lines[index]
        match = _BULLET.match(line)
        if match and len(match.group(1)) == indent:
            items.append([match.group(3)])
        elif line.strip() and (len(line) - len(line.lstrip())) > indent and items:
            items[-1].append(
                line[indent:].lstrip() if not _BULLET.match(line) else line
            )
        elif not line.strip() and index + 1 < len(lines):
            following = lines[index + 1]
            if not following.startswith(" " * (indent + 1)) and not (
                _BULLET.match(following)
                and len(_BULLET.match(following).group(1)) == indent  # type: ignore[union-attr]  # noqa: E501
            ):
                break
        else:
            break
        index += 1
    tag = "ol" if ordered else "ul"
    rendered = []
    for item in items:
        head, rest = item[0], item[1:]
        nested = [r for r in rest if _BULLET.match(r)]
        body = _inline(head, url)
        if nested:
            dedent = min(len(r) - len(r.lstrip()) for r in nested)
            body += _blocks("\n".join(r[dedent:] for r in rest), url)
        elif rest:
            body += "<br/>" + _paragraph(rest, url)
        rendered.append(f"<li>{body}</li>")
    out.append(f"<{tag}>{''.join(rendered)}</{tag}>")
    return index


def _table(lines: list[str], start: int, out: list[str], url: UrlMapper) -> int:
    def cells(line: str) -> list[str]:
        body = line.strip().removeprefix("|").removesuffix("|")
        return [c.strip() for c in re.split(r"(?<!\\)\|", body)]

    header = cells(lines[start])
    index = start + 2
    rows: list[list[str]] = []
    while index < len(lines) and lines[index].lstrip().startswith("|"):
        rows.append(cells(lines[index]))
        index += 1
    head = "".join(f"<th>{_inline(c, url)}</th>" for c in header)
    body = "".join(
        "<tr>" + "".join(f"<td>{_inline(c, url)}</td>" for c in row) + "</tr>"
        for row in rows
    )
    out.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
    return index


def _inline(text: str, url: UrlMapper) -> str:
    codes: list[str] = []

    def keep_code(match: re.Match[str]) -> str:
        codes.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    text = _CODE.sub(keep_code, text)
    escaped = html.escape(text, quote=False)

    def image(match: re.Match[str]) -> str:
        src = html.escape(url(html.unescape(match.group(2))))
        alt = html.escape(_UNESCAPE.sub(r"\1", match.group(1)))
        return f'<img src="{src}" alt="{alt}"/>'

    def link(match: re.Match[str]) -> str:
        href = html.escape(url(html.unescape(match.group(2))))
        return f'<a href="{href}">{match.group(1)}</a>'

    escaped = _IMAGE.sub(image, escaped)
    escaped = _LINK.sub(link, escaped)
    escaped = _BOLD.sub(r"<strong>\1</strong>", escaped)
    escaped = _ITALIC.sub(r"<em>\1</em>", escaped)
    escaped = _UNESCAPE.sub(r"\1", escaped)
    return re.sub("\x00(\\d+)\x00", lambda m: codes[int(m.group(1))], escaped)


_TAGS: Final = frozenset(
    {"p", "br", "h2", "h3", "h4", "strong", "em", "u", "s", "code", "pre"}
    | {"blockquote", "ul", "ol", "li", "a", "img", "table", "thead", "tbody"}
    | {"tr", "th", "td", "hr", "span", "sub", "sup"}
)
_IMAGE_PATHS: Final = ("/files/", "/v1/files/")
_LINK_REL: Final = "noopener noreferrer nofollow"


def _safe_url(tag: str, attr: str, value: str) -> str | None:
    """Keep a link or image address only when it is allowed for its tag."""
    url = value.strip()
    if tag == "a" and attr == "href":
        lowered = url.lower()
        if lowered.startswith(("https://", "http://", "mailto:")):
            return url
        if url.startswith(_IMAGE_PATHS):
            return url
        return None
    if tag == "img" and attr == "src":
        if url.lower().startswith("https://") or url.startswith(_IMAGE_PATHS):
            return url
        return None
    return value


_CLEANER: Final = nh3.Cleaner(
    tags=set(_TAGS),
    clean_content_tags={"script", "style"},
    attributes={"a": {"href"}, "img": {"src", "alt"}},
    allowed_classes={"span": {"math-inline", "math-display"}},
    url_schemes={"http", "https", "mailto"},
    link_rel=_LINK_REL,
    set_tag_attribute_values={"a": {"target": "_blank"}},
    attribute_filter=_safe_url,
    strip_comments=True,
)


def sanitize_html(source: str) -> str:
    """Return ``source`` without tags, attributes and URLs outside the allowlist.

    Sanitizing a sanitized text returns it unchanged.
    """
    return _CLEANER.clean(source).strip()


_DISPLAY_MATH: Final = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
_INLINE_MATH: Final = re.compile(r"(?<![\\$])\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\d)")
_CODE_SPANS: Final = re.compile(r"(<pre>.*?</pre>|<code>.*?</code>)", re.DOTALL)


def _math(part: str) -> str:
    part = _DISPLAY_MATH.sub(
        lambda m: f'<span class="math-display">{m.group(1).strip()}</span>', part
    )
    return _INLINE_MATH.sub(
        lambda m: f'<span class="math-inline">{m.group(1)}</span>', part
    )


def _markdown_to_html(markdown: str) -> str:
    """Convert step markdown (tables, math, ``/files/`` images) to safe HTML."""
    rendered = _blocks(markdown, lambda url: url)
    # The editor has h2-h4: a top heading becomes h2, the small ones h4.
    rendered = re.sub(r"<(/?)h1>", r"<\1h2>", rendered)
    rendered = re.sub(r"<(/?)h[56]>", r"<\1h4>", rendered)
    parts = _CODE_SPANS.split(rendered)
    joined = "".join(p if i % 2 else _math(p) for i, p in enumerate(parts))
    return sanitize_html(joined)


_BREAKS: Final = re.compile(r"<(?:br|/p|/h[2-4]|/li|/tr|/pre|/blockquote|hr)\b[^>]*>")


def _html_to_markdown(source: str) -> str:
    """Lossy: plain text, one paragraph per block, ``- `` for list items."""
    marked = re.sub(r"<li\b[^>]*>", "\n- ", source)
    spaced = _BREAKS.sub("\n", marked)
    text = html.unescape(re.sub(r"<[^>]+>", "", spaced))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n\n".join(line for line in lines if line)


def _hash(content: Any) -> str:
    """Frozen ``canonical_hash``: SHA-256 of the sorted, compact JSON of the content."""
    canonical = json.dumps(
        content, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _convert(content: Any, change: Callable[[dict[str, Any]], bool]) -> bool:
    """Apply ``change`` to every text block of a step content; True if any changed."""
    if not isinstance(content, dict) or not isinstance(content.get("blocks"), list):
        return False
    changed = False
    for block in content["blocks"]:
        if isinstance(block, dict) and block.get("type") == "text":
            changed = change(block) or changed
    return changed


def _to_html(block: dict[str, Any]) -> bool:
    if "html" in block and "markdown" not in block:
        return False
    markdown = block.pop("markdown", None)
    if "html" not in block:
        block["html"] = _markdown_to_html(markdown) if isinstance(markdown, str) else ""
    return True


def _to_markdown(block: dict[str, Any]) -> bool:
    if "html" not in block:
        return False
    value = block.pop("html")
    if "markdown" not in block:
        block["markdown"] = _html_to_markdown(value) if isinstance(value, str) else ""
    return True


def _rewrite(change: Callable[[dict[str, Any]], bool]) -> None:
    """Rewrite the text blocks of every row in batches (keyset on ``id``)."""
    conn = op.get_bind()
    for table, column, hash_column in _TARGETS:
        last = None
        while True:
            rows = conn.execute(
                # Identifiers come from the constant _TARGETS; values are bound.
                # nosemgrep: avoid-sqlalchemy-text
                sa.text(
                    f"SELECT id, {column} FROM lms.{table} "
                    "WHERE (CAST(:last AS uuid) IS NULL OR id > CAST(:last AS uuid)) "
                    f"AND {column}::text LIKE '%\"text\"%' ORDER BY id LIMIT :n"
                ),
                {"last": last, "n": _BATCH},
            ).all()
            if not rows:
                break
            for row_id, content in rows:
                old_hash = _hash(content)
                if _convert(content, change):
                    new_hash = _hash(content)
                    conn.execute(
                        # Identifiers from the constant _TARGETS; values are bound.
                        # nosemgrep: avoid-sqlalchemy-text
                        sa.text(
                            f"UPDATE lms.{table} SET {column} = "
                            "CAST(:value AS jsonb) WHERE id = :id"
                        ),
                        {"value": json.dumps(content), "id": row_id},
                    )
                    # Hashes are compared (draft vs live, revision vs draft) to show
                    # "unpublished changes": move every copy of the old hash along.
                    conn.execute(
                        # Identifiers from the constant _TARGETS; values are bound.
                        # nosemgrep: avoid-sqlalchemy-text
                        sa.text(
                            f"UPDATE lms.{table} SET {hash_column} = :new "
                            f"WHERE id = :id AND {hash_column} = :old"
                        ),
                        {"new": new_hash, "old": old_hash, "id": row_id},
                    )
                    conn.execute(
                        sa.text(
                            "UPDATE lms.course_steps SET live_hash = :new "
                            "WHERE live_hash = :old"
                        ),
                        {"new": new_hash, "old": old_hash},
                    )
            last = str(rows[-1][0])


def upgrade() -> None:
    """Convert text-block markdown to sanitized HTML."""
    _rewrite(_to_html)


def downgrade() -> None:
    """Turn text-block HTML back into markdown (lossy, see the module docstring)."""
    _rewrite(_to_markdown)
