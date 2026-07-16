"""URL normalization and SSRF defenses."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlsplit, urlunsplit

from articlex.errors import InvalidURLError

_MAX_URL_LENGTH = 8192
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x20\x7f]")
_MALFORMED_PERCENT_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")


def normalize_url(value: str) -> str:
    value = value.strip()
    if not value or len(value) > _MAX_URL_LENGTH:
        raise InvalidURLError("URL is empty or exceeds 8192 characters")
    if _CONTROL_CHARACTERS.search(value):
        raise InvalidURLError("URL contains whitespace or control characters")
    if "\\" in value:
        raise InvalidURLError("URL contains an ambiguous backslash")
    if _MALFORMED_PERCENT_ESCAPE.search(value):
        raise InvalidURLError("URL contains a malformed percent escape")
    try:
        parsed = urlsplit(value)
    except ValueError as exc:
        raise InvalidURLError("URL has malformed syntax") from exc
    if parsed.scheme.lower() not in {"http", "https"}:
        raise InvalidURLError("URL must use http or https")
    if not parsed.hostname:
        raise InvalidURLError("URL must include a hostname")
    if parsed.username is not None or parsed.password is not None:
        raise InvalidURLError("URLs containing credentials are not accepted")

    hostname = parsed.hostname.lower().rstrip(".")
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        try:
            hostname = hostname.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise InvalidURLError("URL contains an invalid hostname") from exc
    try:
        port = parsed.port
    except ValueError as exc:
        raise InvalidURLError("URL contains an invalid port") from exc
    default_port = (parsed.scheme.lower() == "https" and port == 443) or (
        parsed.scheme.lower() == "http" and port == 80
    )
    netloc = hostname if port is None or default_port else f"{hostname}:{port}"
    if ":" in hostname and not hostname.startswith("["):
        netloc = f"[{hostname}]" if port is None or default_port else f"[{hostname}]:{port}"

    path = parsed.path or "/"
    return urlunsplit((parsed.scheme.lower(), netloc, path, parsed.query, ""))


def _reject_non_public_ip(address: str) -> None:
    ip = ipaddress.ip_address(address)
    if not ip.is_global:
        raise InvalidURLError(f"URL resolves to a private or non-public address: {ip}")


def resolve_public_addresses(hostname: str, port: int) -> list[str]:
    try:
        records = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise InvalidURLError(f"hostname could not be resolved: {hostname}") from exc
    addresses = list(dict.fromkeys(str(record[4][0]) for record in records))
    if not addresses:
        raise InvalidURLError(f"hostname could not be resolved: {hostname}")
    for address in addresses:
        _reject_non_public_ip(address)
    return addresses


def validate_public_url(value: str) -> str:
    normalized = normalize_url(value)
    parsed = urlsplit(normalized)
    hostname = parsed.hostname or ""
    if hostname == "localhost" or hostname.endswith(".localhost"):
        raise InvalidURLError("localhost URLs are not accepted")

    try:
        _reject_non_public_ip(hostname)
        return normalized
    except ValueError:
        pass

    resolve_public_addresses(
        hostname,
        parsed.port or (443 if parsed.scheme == "https" else 80),
    )
    return normalized
