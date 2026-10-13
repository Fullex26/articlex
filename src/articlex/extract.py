"""HTML and reader-Markdown extraction with completeness validation."""

from __future__ import annotations

import re
from typing import Any

import trafilatura
from lxml import html as lxml_html

from articlex.models import Article

_BLOCK_MARKERS = (
    "security verification",
    "just a moment",
    "verify you are human",
    "one more step",
    "widget containing a cloudflare security challenge",
    "checking your browser",
    "enable javascript and cookies to continue",
)
_PAYWALL_MARKERS = (
    "subscribe to unlock",
    "subscribe to read",
    "subscribe to continue",
    "purchase a subscription",
    "this article is for subscribers",
    "sign in to continue reading",
    "available exclusively to subscribers",
    "subscribe for access",
    "join our membership to read",
    "access unavailable",
    "subscriber access",
)
_PAYWALL_ACTION = re.compile(
    r"\b(?:log\s*in|sign\s*in|register|subscribe|join)\b.{0,40}\b(?:read|access|unlock)\b",
    flags=re.IGNORECASE,
)


def _words(value: str) -> int:
    return len(re.findall(r"\b[\w’'-]+\b", value, flags=re.UNICODE))


def _first(values: list[Any]) -> str | None:
    for value in values:
        if value:
            return str(value).strip()
    return None


def _html_metadata(raw_html: str) -> dict[str, str | None]:
    try:
        tree = lxml_html.fromstring(raw_html)
    except (ValueError, TypeError):
        return {"title": None, "author": None, "published_at": None, "canonical": None}

    def xpath(*queries: str) -> str | None:
        values: list[Any] = []
        for query in queries:
            values.extend(tree.xpath(query))
        return _first(values)

    return {
        "title": xpath(
            "//meta[@property='og:title']/@content",
            "//meta[@name='twitter:title']/@content",
            "//title/text()",
            "//h1[1]//text()",
        ),
        "author": xpath(
            "//meta[@name='author']/@content",
            "//meta[@property='article:author']/@content",
        ),
        "published_at": xpath(
            "//meta[@property='article:published_time']/@content",
            "//meta[@name='date']/@content",
            "//time[1]/@datetime",
        ),
        "canonical": xpath("//link[@rel='canonical']/@href"),
    }


def _visible_html_text(raw_html: str) -> str:
    try:
        tree = lxml_html.fromstring(raw_html)
    except (ValueError, TypeError):
        return raw_html
    for element in tree.xpath("//script|//style|//noscript|//template"):
        element.drop_tree()
    return " ".join(part.strip() for part in tree.itertext() if part.strip())


def _has_article_structure(raw_html: str) -> bool:
    try:
        tree = lxml_html.fromstring(raw_html)
    except (ValueError, TypeError):
        return False
    if tree.xpath("//article | //*[@itemprop='articleBody']"):
        return True
    substantive_paragraphs = 0
    for paragraph in tree.xpath("//p"):
        text = " ".join(part.strip() for part in paragraph.itertext() if part.strip())
        if _words(text) >= 20:
            substantive_paragraphs += 1
    if substantive_paragraphs >= 3:
        return True
    legacy_blocks = re.split(r"(?:<br\s*/?>\s*){2,}", raw_html, flags=re.IGNORECASE)
    substantive_blocks = 0
    for block in legacy_blocks:
        try:
            text = lxml_html.fromstring(f"<div>{block}</div>").text_content()
        except (ValueError, TypeError):
            continue
        if _words(text) >= 20:
            substantive_blocks += 1
    return substantive_blocks >= 3


_PROSE_GLUE = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "as",
        "at",
        "by",
        "from",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "has",
        "have",
        "had",
        "will",
        "would",
        "can",
        "could",
        "should",
        "may",
        "might",
        "must",
        "not",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "their",
        "they",
        "we",
        "he",
        "she",
        "which",
        "who",
        "when",
        "where",
        "while",
        "than",
        "then",
        "also",
        "both",
        "more",
        "less",
        "no",
        "one",
        "into",
        "through",
        "about",
        "after",
        "before",
    ]
)


def is_obfuscated_article_body(markdown: str) -> bool:
    """Reject the high-confidence letter-substituted paywall signature.

    Require BOTH corrupted HTML-link attributes/schemes surviving extraction
    and long prose lacking English grammatical scaffolding. Neither arbitrary
    unfamiliar vocabulary nor malformed markup alone is enough. This is not a
    general language detector and must never decrypt access-controlled bodies.
    """
    prose = re.sub(r"```.*?```|`[^`]*`", "", markdown, flags=re.S)
    fragments = re.findall(r"<[a-z]{1,3}\s+([a-z]{3,8})=[\"\']([a-z]{3,8})://", prose, re.I)
    malformed = any(
        attribute.lower() != "href" and scheme.lower() not in {"http", "https", "ftp"}
        for attribute, scheme in fragments
    )
    if not malformed:
        return False
    for paragraph in re.split(r"\n\s*\n", prose):
        words = re.findall(r"\b[A-Za-z]+\b", re.sub(r"<[^>]+>", "", paragraph).lower())
        glue = sum(word in _PROSE_GLUE for word in words)
        if len(words) >= 18 and glue < 2 and glue / len(words) < 0.06:
            return True
    return False


def _classify(
    markdown: str,
    raw_source: str,
    *,
    min_words: int,
) -> tuple[str, list[str], int]:
    combined = f"{raw_source}\n{markdown}".lower()
    count = _words(markdown)
    warnings: list[str] = []
    if any(marker in combined for marker in _BLOCK_MARKERS):
        warnings.append("bot_challenge")
        return "blocked", warnings, count
    if any(marker in combined for marker in _PAYWALL_MARKERS) or _PAYWALL_ACTION.search(combined):
        warnings.append("subscription_wall")
        return "blocked", warnings, count
    if not markdown.strip():
        warnings.append("no_article_body")
        return "blocked", warnings, count
    if is_obfuscated_article_body(markdown):
        warnings.append("obfuscated_article_body")
        return "blocked", warnings, count
    if count < min_words:
        warnings.append("body_too_short")
        return "partial", warnings, count
    return "full", warnings, count


def extract_html(
    raw_html: str,
    *,
    source_url: str,
    min_words: int = 150,
) -> Article:
    metadata = _html_metadata(raw_html)
    document = trafilatura.bare_extraction(
        raw_html,
        url=source_url,
        with_metadata=True,
        include_comments=False,
        include_tables=True,
        favor_precision=True,
    )
    markdown = (
        trafilatura.extract(
            raw_html,
            url=source_url,
            output_format="markdown",
            include_comments=False,
            include_tables=True,
            include_links=True,
            include_images=False,
            include_formatting=True,
            favor_precision=True,
        )
        or ""
    )

    title = metadata["title"] or "Untitled article"
    author = metadata["author"]
    published_at = metadata["published_at"]
    canonical = metadata["canonical"] or source_url
    if document is not None:
        title = getattr(document, "title", None) or title
        author = getattr(document, "author", None) or author
        published_at = getattr(document, "date", None) or published_at
        canonical = getattr(document, "url", None) or canonical

    completeness, warnings, word_count = _classify(
        markdown,
        _visible_html_text(raw_html),
        min_words=min_words,
    )
    if completeness == "full" and not _has_article_structure(raw_html):
        completeness = "partial"
        warnings.append("no_article_structure")
    return Article(
        title=str(title).strip(),
        markdown=markdown.strip(),
        source_url=source_url,
        canonical_url=str(canonical).strip() if canonical else source_url,
        author=str(author).strip() if author else None,
        published_at=str(published_at).strip() if published_at else None,
        word_count=word_count,
        completeness=completeness,  # type: ignore[arg-type]
        warnings=warnings,
    )


def extract_jina_markdown(
    raw_markdown: str,
    *,
    source_url: str,
    min_words: int = 150,
) -> Article:
    preamble, separator, body = raw_markdown.partition("Markdown Content:")
    markdown = body.strip() if separator else raw_markdown.strip()
    fields: dict[str, str] = {}
    for line in preamble.splitlines():
        key, marker, value = line.partition(":")
        if marker and key in {"Title", "URL Source", "Published Time"}:
            fields[key] = value.strip()
    title = fields.get("Title")
    if not title:
        match = re.search(r"^#\s+(.+)$", markdown, re.MULTILINE)
        title = match.group(1).strip() if match else "Untitled article"

    completeness, warnings, word_count = _classify(markdown, raw_markdown, min_words=min_words)
    return Article(
        title=title,
        markdown=markdown,
        source_url=source_url,
        canonical_url=fields.get("URL Source", source_url),
        published_at=fields.get("Published Time"),
        word_count=word_count,
        completeness=completeness,  # type: ignore[arg-type]
        warnings=warnings,
    )
