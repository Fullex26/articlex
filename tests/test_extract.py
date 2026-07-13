from __future__ import annotations

from pathlib import Path

import pytest

from articlex.extract import extract_html, extract_jina_markdown

FIXTURES = Path(__file__).parent / "fixtures"


def test_extract_html_returns_clean_article_metadata() -> None:
    article = extract_html(
        (FIXTURES / "full_article.html").read_text(),
        source_url="https://example.com/story",
    )
    assert article.title == "A complete synthetic article"
    assert article.author == "Test Author"
    assert article.canonical_url == "https://example.com/story"
    assert article.word_count >= 180
    assert "Home World Markets" not in article.markdown
    assert article.completeness == "full"


def test_extract_html_rejects_subscription_shell() -> None:
    article = extract_html(
        (FIXTURES / "paywall_shell.html").read_text(),
        source_url="https://example.com/story",
    )
    assert article.completeness == "blocked"
    assert "subscription_wall" in article.warnings


@pytest.mark.parametrize(
    "message",
    [
        "This story is available exclusively to subscribers. Subscribe for access.",
        "Access unavailable. Join our membership to read the full story.",
        "Please log in to read this article.",
        "Register to read the full article.",
    ],
)
def test_long_subscription_shell_is_never_complete(message: str) -> None:
    filler = "Account support and membership information. " * 100
    raw = f"""
    <html><head><title>Subscriber access</title></head>
    <body><main><h1>Subscriber access</h1><p>{message}</p><p>{filler}</p></main></body></html>
    """
    article = extract_html(raw, source_url="https://example.com/story")
    assert article.completeness == "blocked"
    assert "subscription_wall" in article.warnings


def test_legacy_article_with_substantive_paragraphs_is_complete() -> None:
    paragraphs = "".join(
        f"<p>{'legacy article sentence with meaningful reporting detail ' * 8}</p>"
        for _ in range(4)
    )
    raw = f"<html><head><title>Legacy report</title></head><body>{paragraphs}</body></html>"
    article = extract_html(raw, source_url="https://example.com/legacy", min_words=150)
    assert article.completeness == "full"
    assert "no_article_structure" not in article.warnings


def test_legacy_break_delimited_article_is_complete() -> None:
    block = "legacy article sentence with meaningful reporting detail " * 12
    body = "<br><br>".join([block] * 4)
    raw = f"<html><head><title>Legacy report</title></head><body>{body}</body></html>"
    article = extract_html(raw, source_url="https://example.com/legacy-breaks", min_words=150)
    assert article.completeness == "full"


def test_long_unstructured_page_is_not_a_full_article() -> None:
    filler = "Navigation account support market data products services " * 80
    raw = f"""
    <html><head><title>Portal</title></head>
    <body><main><h1>Portal</h1><div>{filler}</div></main></body></html>
    """
    article = extract_html(raw, source_url="https://example.com/story")
    assert article.completeness != "full"
    assert "no_article_structure" in article.warnings


def test_jina_login_shell_is_never_complete() -> None:
    filler = "Navigation account support market data products services " * 100
    raw = (
        "Title: Member story\n"
        "URL Source: https://example.com/story\n"
        "Markdown Content:\n"
        f"Please log in to read this article.\n\n{filler}"
    )
    article = extract_jina_markdown(raw, source_url="https://example.com/story", min_words=150)
    assert article.completeness == "blocked"
    assert "subscription_wall" in article.warnings


def test_hidden_paywall_copy_does_not_block_a_complete_article() -> None:
    raw = (
        (FIXTURES / "full_article.html")
        .read_text()
        .replace(
            "</body>",
            '<script>const unusedMessage = "Subscribe to unlock this article";</script></body>',
        )
    )
    article = extract_html(raw, source_url="https://example.com/story")
    assert article.completeness == "full"
    assert "subscription_wall" not in article.warnings


def test_extract_jina_markdown_strips_reader_preamble() -> None:
    raw = """Title: A test story
URL Source: https://example.com/story
Published Time: 2026-07-13T10:00:00Z

Markdown Content:
# A test story

""" + ("This is useful article text with context and detail. " * 70)
    article = extract_jina_markdown(raw, source_url="https://example.com/story")
    assert article.title == "A test story"
    assert not article.markdown.startswith("Title:")
    assert article.completeness == "full"
