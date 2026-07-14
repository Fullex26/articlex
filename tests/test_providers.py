from __future__ import annotations

from pathlib import Path

import pytest

from articlex.errors import RetrievalError
from articlex.fetch import FetchResponse
from articlex.providers import (
    BrowserProfileProvider,
    JinaProvider,
    _browser_host_resolver_rule,
    _browser_request_allowed,
    _capture_browser_html,
    _result_from_html,
)

FIXTURES = Path(__file__).parent / "fixtures"


class StaticFetcher:
    def __init__(self, response: FetchResponse) -> None:
        self.response = response

    def get(self, *_args: object, **_kwargs: object) -> FetchResponse:
        return self.response


def response(*, status: int = 200, content_type: str = "text/html") -> FetchResponse:
    return FetchResponse(
        requested_url="https://example.com/story",
        final_url="https://example.com/story",
        status_code=status,
        text=(FIXTURES / "full_article.html").read_text(),
        content_type=content_type,
        duration_ms=5,
    )


@pytest.mark.parametrize(
    ("status", "content_type", "expected_status"),
    [
        (404, "text/html", "http_error"),
        (206, "text/html", "partial_response"),
        (200, "application/json", "unsupported_content_type"),
    ],
)
def test_html_provider_never_exposes_ineligible_transport_as_candidate(
    status: int, content_type: str, expected_status: str
) -> None:
    result = _result_from_html(
        provider="direct",
        original_url="https://example.com/story",
        requested_url="https://example.com/story",
        fetcher=StaticFetcher(response(status=status, content_type=content_type)),  # type: ignore[arg-type]
        min_words=150,
    )
    assert result.article is None
    assert result.attempt.status == expected_status


def test_html_provider_rejects_login_destination() -> None:
    login_response = response()
    login_response.final_url = "https://example.com/login"
    result = _result_from_html(
        provider="direct",
        original_url="https://example.com/story",
        requested_url="https://example.com/story",
        fetcher=StaticFetcher(login_response),  # type: ignore[arg-type]
        min_words=150,
    )
    assert result.article is None
    assert result.attempt.status == "blocked"


def test_jina_provider_rejects_http_error_body() -> None:
    fetcher = StaticFetcher(response(status=404, content_type="text/plain"))
    result = JinaProvider(fetcher, min_words=10).retrieve(  # type: ignore[arg-type]
        "https://example.com/story"
    )
    assert result.article is None
    assert result.attempt.status == "http_error"


def test_jina_provider_rejects_partial_response() -> None:
    fetcher = StaticFetcher(response(status=206, content_type="text/plain"))
    result = JinaProvider(fetcher, min_words=10).retrieve(  # type: ignore[arg-type]
        "https://example.com/story"
    )
    assert result.article is None
    assert result.attempt.status == "partial_response"


def test_browser_request_guard_allows_only_the_pinned_article_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )
    assert _browser_request_allowed("https://www.ft.com/content/story", "www.ft.com")
    assert not _browser_request_allowed("https://assets.ft.com/script.js", "www.ft.com")
    assert not _browser_request_allowed("http://127.0.0.1/private", "www.ft.com")
    assert _browser_request_allowed("data:text/plain,ok", "www.ft.com")


def test_browser_host_resolver_rule_pins_validated_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )
    assert _browser_host_resolver_rule("www.ft.com") == (
        "--host-resolver-rules=MAP www.ft.com 93.184.216.34, EXCLUDE localhost"
    )


def test_browser_context_closes_when_navigation_fails() -> None:
    class FailingPage:
        url = "https://www.ft.com/story"

        def goto(self, *_args: object, **_kwargs: object) -> None:
            raise RuntimeError("navigation failed")

    class FakeContext:
        pages = [FailingPage()]
        closed = False

        def route(self, *_args: object, **_kwargs: object) -> None:
            pass

        def close(self) -> None:
            self.closed = True

    context = FakeContext()
    with pytest.raises(RuntimeError, match="navigation failed"):
        _capture_browser_html(
            context,  # type: ignore[arg-type]
            "https://www.ft.com/story",
            "www.ft.com",
            timeout=1,
        )
    assert context.closed is True


def test_authenticated_browser_requires_https_before_launch(tmp_path: Path) -> None:
    provider = BrowserProfileProvider(
        tmp_path,
        allowed_domains=("ft.com",),
    )
    with pytest.raises(RetrievalError, match="HTTPS"):
        provider.retrieve("http://ft.com/story")


def test_authenticated_browser_rejects_unrelated_publishers_before_launch(tmp_path: Path) -> None:
    provider = BrowserProfileProvider(
        tmp_path,
        allowed_domains=("ft.com",),
    )
    with pytest.raises(RetrievalError, match="not allowed"):
        provider.retrieve("https://example.com/story")
