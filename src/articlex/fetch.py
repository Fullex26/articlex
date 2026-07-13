"""Bounded HTTP retrieval with redirect-by-redirect SSRF validation."""

from __future__ import annotations

import http.cookiejar
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import httpx

from articlex.errors import BodyTooLargeError, RetrievalError
from articlex.urls import resolve_public_addresses, validate_public_url

_DEFAULT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/json,text/plain;q=0.9,*/*;q=0.5",
    "Accept-Language": "en-GB,en;q=0.9",
    "User-Agent": "articlex/0.1 (+https://github.com/Fullex26/articlex)",
}


@dataclass(slots=True)
class FetchResponse:
    requested_url: str
    final_url: str
    status_code: int
    text: str
    content_type: str
    duration_ms: int


class _PinnedTransport(httpx.BaseTransport):
    """Connect to a validated IP while preserving the HTTP host and TLS SNI."""

    def __init__(
        self,
        inner: httpx.BaseTransport | None = None,
        *,
        transport_factory: Callable[[], httpx.BaseTransport] | None = None,
    ) -> None:
        if inner is not None and transport_factory is not None:
            raise ValueError("inner and transport_factory are mutually exclusive")
        self._fixed_inner = inner
        self._transport_factory = transport_factory or httpx.HTTPTransport
        self._host_transports: dict[tuple[str, str, str, int], httpx.BaseTransport] = {}

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        original_url = httpx.URL(validate_public_url(str(request.url)))
        hostname = original_url.host
        if not hostname:
            raise RetrievalError("request URL has no hostname")
        port = original_url.port or (443 if original_url.scheme == "https" else 80)
        addresses = resolve_public_addresses(hostname, port)
        headers = request.headers.copy()
        headers["Host"] = original_url.netloc.decode("ascii")
        extensions = dict(request.extensions)
        extensions["sni_hostname"] = hostname
        last_error: httpx.ConnectError | httpx.ConnectTimeout | None = None
        for address in addresses:
            pinned_url = original_url.copy_with(host=address)
            pinned_request = httpx.Request(
                request.method,
                pinned_url,
                headers=headers,
                stream=request.stream,
                extensions=extensions,
            )
            pool_key = (original_url.scheme, hostname, address, port)
            transport = self._fixed_inner
            if transport is None:
                transport = self._host_transports.get(pool_key)
                if transport is None:
                    transport = self._transport_factory()
                    self._host_transports[pool_key] = transport
            try:
                response = transport.handle_request(pinned_request)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last_error = exc
                continue
            return httpx.Response(
                response.status_code,
                headers=response.headers,
                stream=response.stream,
                extensions=response.extensions,
                request=request,
            )
        if last_error is not None:
            raise last_error
        raise RetrievalError("hostname had no usable public addresses")

    def close(self) -> None:
        if self._fixed_inner is not None:
            self._fixed_inner.close()
        for transport in self._host_transports.values():
            transport.close()
        self._host_transports.clear()


class HttpFetcher:
    def __init__(
        self,
        *,
        timeout: float = 30.0,
        max_bytes: int = 10_000_000,
        max_redirects: int = 5,
        cookie_file: str | Path | None = None,
    ) -> None:
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.max_redirects = max_redirects

        self.client = httpx.Client(
            timeout=httpx.Timeout(timeout),
            follow_redirects=False,
            headers=_DEFAULT_HEADERS,
            transport=_PinnedTransport(),
        )
        if cookie_file:
            self._load_cookie_file(Path(cookie_file))

    def _load_cookie_file(self, path: Path) -> None:
        if not path.is_file():
            raise RetrievalError(f"cookie file does not exist: {path}")
        jar = http.cookiejar.MozillaCookieJar(str(path))
        try:
            jar.load(ignore_discard=True, ignore_expires=True)
        except (OSError, http.cookiejar.LoadError) as exc:
            raise RetrievalError(f"could not read Netscape cookie file: {path}") from exc
        for cookie in jar:
            if cookie.value is None:
                continue
            self.client.cookies.set(
                cookie.name,
                cookie.value,
                domain=cookie.domain,
                path=cookie.path,
            )

    def close(self) -> None:
        self.client.close()

    def get(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        retries: int = 1,
    ) -> FetchResponse:
        start = time.monotonic()
        last_error: Exception | None = None
        for retry in range(retries + 1):
            try:
                response = self._get_once(
                    url,
                    headers=headers,
                )
                if response.status_code not in {429, 500, 502, 503, 504} or retry == retries:
                    response.duration_ms = int((time.monotonic() - start) * 1000)
                    return response
            except (httpx.HTTPError, RetrievalError) as exc:
                last_error = exc
                if retry == retries:
                    break
            time.sleep(min(0.5 * (2**retry), 2.0))
        if isinstance(last_error, RetrievalError):
            raise last_error
        raise RetrievalError(f"request failed: {last_error}") from last_error

    def _get_once(
        self,
        url: str,
        *,
        headers: dict[str, str] | None,
    ) -> FetchResponse:
        requested_url = validate_public_url(url)
        current = requested_url
        request_headers = dict(headers or {})
        for redirect_number in range(self.max_redirects + 1):
            current = validate_public_url(current)
            with self.client.stream("GET", current, headers=request_headers) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise RetrievalError("redirect response did not include a Location header")
                    if redirect_number == self.max_redirects:
                        raise RetrievalError("too many redirects")
                    current = urljoin(str(response.url), location)
                    continue

                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise BodyTooLargeError(f"response exceeded {self.max_bytes} bytes")
                    chunks.append(chunk)
                payload = b"".join(chunks)
                encoding = response.encoding or "utf-8"
                text = payload.decode(encoding, errors="replace")
                return FetchResponse(
                    requested_url=requested_url,
                    final_url=str(response.url),
                    status_code=response.status_code,
                    text=text,
                    content_type=response.headers.get("content-type", ""),
                    duration_ms=0,
                )
        raise RetrievalError("too many redirects")
