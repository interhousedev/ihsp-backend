"""Iframes in text blocks, TurboWarp, the Scratch editor and custom embeds."""

from app.modules.lms.domain.embed_providers import (
    EmbedUrlError,
    normalize_custom_origin,
    normalize_embed,
)
from app.modules.lms.domain.step_content import TextBlock
from app.shared.rich_text import sanitize_html

import pytest


def test_https_iframe_is_kept_with_title_and_height() -> None:
    html = sanitize_html(
        '<iframe src="https://example.com/x?a=1&b=2" title="T" height="400" '
        'width="9" sandbox="allow-top-navigation" allow="camera" '
        'onload="alert(1)" srcdoc="<b>x</b>"></iframe>'
    )

    assert html == (
        '<iframe src="https://example.com/x?a=1&amp;b=2" title="T" '
        'height="400"></iframe>'
    )


@pytest.mark.parametrize(
    "src",
    [
        "http://example.com/",
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "/files/x",
        "//example.com/",
    ],
)
def test_iframe_without_https_src_loses_it(src: str) -> None:
    assert "src" not in sanitize_html(f'<iframe src="{src}"></iframe>')


def test_bad_height_and_scripts_are_dropped() -> None:
    html = sanitize_html(
        '<iframe src="https://a.com/" height="99999"></iframe><script>x</script>'
    )

    assert html == '<iframe src="https://a.com/"></iframe>'


def test_text_block_rewrites_provider_iframes_to_players() -> None:
    block = TextBlock(
        id="t",
        html=(
            '<iframe src="https://scratch.mit.edu/projects/10128407/"></iframe>'
            '<iframe src="https://turbowarp.org/10128407/editor"></iframe>'
            '<iframe src="https://www.youtube.com/watch?v=dQw4w9WgXcQ"></iframe>'
            '<iframe src="https://example.com/page"></iframe>'
        ),
    )

    assert "https://scratch.mit.edu/projects/10128407/embed" in block.html
    assert "https://turbowarp.org/10128407/editor" in block.html
    assert "youtube-nocookie.com/embed/dQw4w9WgXcQ" in block.html
    assert 'src="https://example.com/page"' in block.html


def test_turbowarp_urls() -> None:
    assert normalize_embed("https://turbowarp.org/123").embed_url == (
        "https://turbowarp.org/123/embed"
    )
    editor = normalize_embed("https://turbowarp.org/123/editor")
    assert editor.embed_url == "https://turbowarp.org/123/editor"
    assert normalize_embed("https://turbowarp.org/editor").embed_url == (
        "https://turbowarp.org/editor"
    )
    assert editor.frame_origin == "https://turbowarp.org"


def test_scratch_editor_is_accepted_as_a_link() -> None:
    embed = normalize_embed(
        "https://scratch.mit.edu/projects/editor/?tutorial=getStarted"
    )

    assert embed.open_url == (
        "https://scratch.mit.edu/projects/editor/?tutorial=getStarted"
    )


def test_custom_embeds_only_when_allowed() -> None:
    with pytest.raises(EmbedUrlError):
        normalize_embed("https://example.com/app")
    custom = normalize_embed("https://example.com/app", allow_custom=True)
    assert (custom.provider, custom.frame_origin) == ("custom", "https://example.com")
    with pytest.raises(EmbedUrlError):
        normalize_embed("http://example.com/app", allow_custom=True)


@pytest.mark.parametrize(
    "value", ["http://a.com", "https://1.2.3.4", "https://a.com:444", "localhost"]
)
def test_custom_origin_rejects(value: str) -> None:
    with pytest.raises(EmbedUrlError):
        normalize_custom_origin(value)


def test_custom_origin_reduces_to_origin() -> None:
    assert normalize_custom_origin("Example.com/x?y") == "https://example.com"
