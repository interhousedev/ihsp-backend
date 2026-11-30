"""Cartridge HTML to markdown, for the parts of a step that stay markdown.

Flash cards and questions hold markdown (GFM tables, ``$...$`` math, images as
``![alt](/files/<id>)``); text blocks hold HTML. Cartridge pages are HTML from
many tools (Canvas, OpenStax, MIT OCW, Moodle), so the conversion is forgiving:
unknown tags keep their text, scripts and styles are dropped, MathML keeps its
TeX annotation when there is one. Every ``src``/``href`` passes through a
callback that rewrites it (to an uploaded file, or to a plain link).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Final, Literal

UrlKind = Literal["link", "image", "media"]
UrlRewriter = Callable[[str, UrlKind], str | None]

_VOID: Final = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta"}
    | {"param", "source", "track", "wbr"}
)
_DROP: Final = frozenset(
    {"script", "style", "head", "noscript", "template", "button", "select", "form"}
)
_BLOCK: Final = frozenset(
    {"p", "div", "section", "article", "header", "footer", "main", "figure"}
    | {"aside", "nav", "body", "html", "figcaption", "dl", "dd", "dt", "center"}
    | {"details", "summary", "caption"}
)
_VIDEO_HOSTS: Final = re.compile(
    r"(youtube\.com|youtu\.be|youtube-nocookie\.com|vimeo\.com)", re.IGNORECASE
)
_ESCAPE: Final = re.compile(r"([\\`*_\[\]])")
_SPACES: Final = re.compile(r"[ \t\r\n\f\v]+")


@dataclass(slots=True)
class _Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["_Node | str"] = field(default_factory=list)


class _TreeBuilder(HTMLParser):
    """A lenient DOM: unclosed tags close with their parent."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("root")
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = _Node(tag.lower(), {k.lower(): v or "" for k, v in attrs})
        if node.tag in {"p", "li"}:
            self._close_open(node.tag)
        self.stack[-1].children.append(node)
        if node.tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = _Node(tag.lower(), {k.lower(): v or "" for k, v in attrs})
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == name:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)

    def _close_open(self, tag: str) -> None:
        if len(self.stack) > 1 and self.stack[-1].tag == tag:
            self.stack.pop()


@dataclass(slots=True)
class HtmlConversion:
    """Markdown of a page plus the video links found in its iframes."""

    markdown: str
    title: str
    videos: list[str]


class _Renderer:
    def __init__(self, rewrite: UrlRewriter) -> None:
        self.rewrite = rewrite
        self.videos: list[str] = []
        self.title = ""

    # - - - blocks - - -

    def blocks(self, node: _Node, depth: int = 0) -> str:
        parts: list[str] = []
        inline: list[str] = []

        def flush() -> None:
            text = "".join(inline).strip()
            inline.clear()
            if text:
                parts.append(text)

        for item in node.children:
            if isinstance(item, str):
                inline.append(_text(item))
                continue
            block = self.block(item, depth)
            if block is None:
                inline.append(self.inline(item))
            else:
                flush()
                if block.strip():
                    parts.append(block.strip("\n"))
        flush()
        return "\n\n".join(parts)

    def block(self, node: _Node, depth: int) -> str | None:  # noqa: C901 - a dispatch
        tag = node.tag
        if tag == "title" or tag in _DROP:
            return None
        if tag in _BLOCK:
            return self.blocks(node, depth)
        if len(tag) == 2 and tag[0] == "h" and tag[1] in "123456":
            text = self.inline_children(node).strip()
            return f"{'#' * int(tag[1])} {text}" if text else ""
        if tag in {"ul", "ol"}:
            return self.list(node, depth, ordered=tag == "ol")
        if tag == "blockquote":
            inner = self.blocks(node, depth)
            return "\n".join(f"> {line}" if line else ">" for line in inner.split("\n"))
        if tag == "pre":
            code = "".join(_raw(node)).strip("\n")
            return f"```\n{code}\n```"
        if tag == "table":
            return self.table(node)
        if tag == "hr":
            return "---"
        if tag in {"iframe", "video", "audio", "embed", "object"}:
            return self.media(node)
        return None

    def list(self, node: _Node, depth: int, *, ordered: bool) -> str:
        lines: list[str] = []
        number = 0
        for item in node.children:
            if not isinstance(item, _Node) or item.tag != "li":
                continue
            number += 1
            marker = f"{number}. " if ordered else "- "
            body = self.blocks(item, depth + 1) or ""
            pad = " " * len(marker)
            first, *rest = body.split("\n") if body else [""]
            lines.append(marker + first)
            lines.extend(pad + line if line else "" for line in rest)
        return "\n".join(lines)

    def table(self, node: _Node) -> str:
        rows: list[list[str]] = []
        for row in _find_all(node, "tr"):
            cells = [
                self.inline_children(cell)
                .strip()
                .replace("|", "\\|")
                .replace("\n", " ")
                for cell in row.children
                if isinstance(cell, _Node) and cell.tag in {"td", "th"}
            ]
            if cells:
                rows.append(cells)
        if not rows:
            return ""
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n".join(lines)

    def media(self, node: _Node) -> str:
        sources = [node.attrs.get("src") or node.attrs.get("data", "")]
        sources += [
            s.attrs.get("src", "") for s in _find_all(node, "source") if s.attrs
        ]
        out: list[str] = []
        for src in filter(None, sources):
            if node.tag == "iframe" and _VIDEO_HOSTS.search(src):
                self.videos.append(_absolute_video(src))
                continue
            url = self.rewrite(src, "media")
            if url:
                label = node.attrs.get("title") or src.rsplit("/", 1)[-1] or url
                out.append(f"[{_escape(label)}]({url})")
        return "\n\n".join(out)

    # - - - inline - - -

    def inline_children(self, node: _Node) -> str:
        return "".join(
            _text(c) if isinstance(c, str) else self.inline(c) for c in node.children
        )

    def inline(self, node: _Node) -> str:  # noqa: C901 - a dispatch
        tag = node.tag
        if tag == "title":
            self.title = _plain(node)
            return ""
        if tag in _DROP:
            return ""
        if tag == "br":
            return "  \n"
        if tag == "math":
            return _math(node)
        inner = self.inline_children(node)
        if tag in {"strong", "b"}:
            return _wrap(inner, "**")
        if tag in {"em", "i"}:
            return _wrap(inner, "*")
        if tag in {"code", "kbd", "samp", "tt"}:
            code = "".join(_raw(node))
            return f"`{code}`" if code.strip() else ""
        if tag == "img":
            src = node.attrs.get("src", "")
            url = self.rewrite(src, "image") if src else None
            alt = node.attrs.get("alt", "").replace("]", " ").replace("[", " ")
            return f"![{alt.strip()}]({url})" if url else alt
        if tag == "a":
            href = node.attrs.get("href", "").strip()
            label = inner.strip()
            if not href or href.startswith(("#", "javascript:")):
                return inner
            url = self.rewrite(href, "link")
            if not url:
                return inner
            return f"[{label or _escape(url)}]({url})"
        if tag in {"iframe", "video", "audio", "embed", "object"}:
            return self.media(node)
        block = self.block(node, 0)
        return block if block is not None else inner


def html_to_markdown(source: str, rewrite: UrlRewriter) -> HtmlConversion:
    """Convert an HTML document or fragment to step markdown."""
    builder = _TreeBuilder()
    builder.feed(source)
    builder.close()
    renderer = _Renderer(rewrite)
    body = next(iter(_find_all(builder.root, "body")), None)
    markdown = renderer.blocks(body or builder.root)
    if body is not None and not renderer.title:
        head = next(iter(_find_all(builder.root, "title")), None)
        renderer.title = _plain(head) if head is not None else ""
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()
    return HtmlConversion(
        markdown=markdown, title=renderer.title.strip(), videos=renderer.videos
    )


def _find_all(node: _Node, tag: str) -> list[_Node]:
    found: list[_Node] = []
    for item in node.children:
        if isinstance(item, _Node):
            if item.tag == tag:
                found.append(item)
            found.extend(_find_all(item, tag))
    return found


def _raw(node: _Node) -> list[str]:
    out: list[str] = []
    for item in node.children:
        if isinstance(item, str):
            out.append(item)
        elif item.tag == "br":
            out.append("\n")
        else:
            out.extend(_raw(item))
    return out


def _plain(node: _Node) -> str:
    return _SPACES.sub(" ", "".join(_raw(node))).strip()


def _text(data: str) -> str:
    return _escape(_SPACES.sub(" ", data))


def _escape(text: str) -> str:
    return _ESCAPE.sub(r"\\\1", text)


def _wrap(inner: str, mark: str) -> str:
    stripped = inner.strip()
    if not stripped:
        return inner
    lead = inner[: len(inner) - len(inner.lstrip())]
    trail = inner[len(inner.rstrip()) :]
    return f"{lead}{mark}{stripped}{mark}{trail}"


def _math(node: _Node) -> str:
    for annotation in _find_all(node, "annotation"):
        if "tex" in annotation.attrs.get("encoding", "").lower():
            tex = "".join(_raw(annotation)).strip()
            if tex:
                display = node.attrs.get("display") == "block"
                return f"$${tex}$$" if display else f"${tex}$"
    return _escape(_plain(node))


def _absolute_video(src: str) -> str:
    return "https:" + src if src.startswith("//") else src
