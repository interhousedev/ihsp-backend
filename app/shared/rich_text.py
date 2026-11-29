"""The HTML of text blocks: one allowlist, applied whenever a text block is built.

Text blocks hold HTML written by the visual editor (or converted from markdown that
an AI or an old block produced). The learner page puts it into the DOM as is, so
everything stored goes through ``sanitize_html``: a small set of tags, links only
to ``http(s)``/``mailto`` or our own files (opening in a new tab, ``rel`` forced),
images only from
``https`` or our own files, ``<span>`` only as a math holder
(``math-inline`` / ``math-display``, the TeX is its text), and ``<iframe>`` with
an ``https`` ``src``, a ``title`` and a ``height`` only. Which frame origins may
load is decided when the LMS renders the lesson (the approved embed origins);
other frames become links there, and the player sets the sandbox.
"""

import html
import re
from typing import Final

from app.shared.markdown_html import markdown_to_html as _markdown_blocks

import nh3

_TAGS: Final = frozenset(
    {"p", "br", "h2", "h3", "h4", "strong", "em", "u", "s", "code", "pre"}
    | {"blockquote", "ul", "ol", "li", "a", "img", "table", "thead", "tbody"}
    | {"tr", "th", "td", "hr", "span", "sub", "sup", "iframe"}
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
    if tag == "iframe" and attr == "src":
        return url if url.lower().startswith("https://") and " " not in url else None
    if tag == "iframe" and attr == "height":
        return url if url.isdigit() and 100 <= int(url) <= 2000 else None
    return value


_CLEANER: Final = nh3.Cleaner(
    tags=set(_TAGS),
    clean_content_tags={"script", "style"},
    attributes={
        "a": {"href"},
        "img": {"src", "alt"},
        "iframe": {"src", "title", "height"},
    },
    allowed_classes={"span": {"math-inline", "math-display"}},
    url_schemes={"http", "https", "mailto"},
    link_rel=_LINK_REL,
    set_tag_attribute_values={"a": {"target": "_blank"}},
    attribute_filter=_safe_url,
    strip_comments=True,
)


def sanitize_html(source: str) -> str:
    """Return ``source`` with every tag, attribute and URL outside the allowlist gone.

    Sanitizing a sanitized text returns it unchanged.
    """
    return _CLEANER.clean(source).strip()


def html_to_text(source: str) -> str:
    """Return the plain text of text-block HTML.

    Tags are dropped, line breaks and list items end a line, and paragraphs,
    headings and lists are separated by a blank line.
    """
    spaced = re.sub(r"<(?:br|/li|/tr)\b[^>]*>", "\n", source)
    spaced = re.sub(
        r"<(?:/p|/h[1-6]|/ul|/ol|/table|/pre|/blockquote|hr)\b[^>]*>",
        "\n\n",
        spaced,
    )
    text = html.unescape(re.sub(r"<[^>]+>", "", spaced))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    joined = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", joined).strip()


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


def markdown_to_html(markdown: str) -> str:
    """Step markdown (GFM tables, ``$...$`` math, ``/files/`` images) as HTML."""
    rendered = _markdown_blocks(markdown, lambda url: url)
    # The editor has h2-h4: a top heading becomes h2, the small ones h4.
    rendered = re.sub(r"<(/?)h1>", r"<\1h2>", rendered)
    rendered = re.sub(r"<(/?)h[56]>", r"<\1h4>", rendered)
    parts = _CODE_SPANS.split(rendered)
    joined = "".join(p if i % 2 else _math(p) for i, p in enumerate(parts))
    return sanitize_html(joined)
