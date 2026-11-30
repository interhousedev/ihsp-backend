"""Step markdown to simple, valid HTML.

Markdown here is what authors and AI wrote for steps: headings, paragraphs, lists,
quotes, fenced code, GFM tables, links and images (``![alt](/files/<id>)``). The
output is not sanitized; callers that store or show it sanitize it
(``app.shared.rich_text``).
"""

import html
import re
from collections.abc import Callable
from typing import Final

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


def markdown_to_html(markdown: str, url: UrlMapper) -> str:  # noqa: C901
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
                f"<blockquote>{markdown_to_html(chr(10).join(quoted), url)}</blockquote>"  # noqa: E501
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
            body += markdown_to_html("\n".join(r[dedent:] for r in rest), url)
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
