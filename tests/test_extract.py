from __future__ import annotations

from pathlib import Path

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
