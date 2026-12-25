"""Resolve known short links using only public HTTP redirect headers."""

import socket
import ssl
from http.client import HTTPConnection, HTTPException
from ipaddress import ip_address
from urllib.parse import SplitResult, parse_qs, quote, urljoin, urlsplit

from .exceptions import CongetError

_SHORTENERS = frozenset({"vk.cc", "bit.ly", "t.co", "tinyurl.com"})
_MAX_REDIRECTS = 5
_TIMEOUT = 10


def _public_addresses(parts: SplitResult):
    host = parts.hostname
    if (
        parts.scheme not in {"http", "https"}
        or not host
        or parts.username is not None
        or not host.isascii()
        or "%" in host
        or parts.netloc.endswith(":")
        or parts.port == 0
    ):
        raise CongetError("Expected a public HTTP(S) URL without credentials")

    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise CongetError(f"Cannot resolve host {host}: {exc}") from exc
    if not addresses:
        raise CongetError("No addresses found for short link or destination")
    for _, _, _, _, address in addresses:
        ip = ip_address(address[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise CongetError(
                "Short link or destination resolves to a non-public address"
            )
    return addresses


def _redirect(parts: SplitResult, addresses) -> str:
    # Connect directly to a checked sockaddr. Keep the original name for Host,
    # SNI and certificate verification, without another DNS lookup or proxy.
    for family, kind, proto, _, address in addresses:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(_TIMEOUT)
            sock.connect(address)
            break
        except OSError as exc:
            sock.close()
            last_error = exc
    else:
        raise last_error

    connection = HTTPConnection(parts.hostname, address[1], timeout=_TIMEOUT)
    try:
        connection.sock = sock
        if parts.scheme == "https":
            connection.sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=parts.hostname
            )
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        connection.request(
            "GET",
            quote(target, safe="/?:@!$&'()*+,;=%-._~"),
            headers={"Host": parts.netloc, "Connection": "close"},
        )
        with connection.getresponse() as response:
            if response.status not in {301, 302, 303, 307, 308}:
                raise CongetError(
                    f"No public redirect (HTTP {response.status}). "
                    "The link may be invalid or require confirmation."
                )
            locations = response.headers.get_all("Location", [])
            if len(locations) != 1 or not locations[0].strip():
                raise CongetError("Missing or ambiguous redirect Location")
            return locations[0].strip()
    finally:
        connection.close()


def _vk_destination(source: SplitResult, redirect: SplitResult) -> str | None:
    """Read the public target embedded in vk.cc's own Location header."""
    if redirect.hostname not in {"vkontakte.ru", "vk.com", "vk.ru"}:
        return None
    if redirect.path == "/cc" or (
        redirect.hostname == "vkontakte.ru" and redirect.path in {"", "/"}
    ):
        raise CongetError("VK did not disclose a public destination")
    if redirect.path != "/away.php":
        return None
    query = parse_qs(redirect.query, keep_blank_values=True)
    targets = query.get("to", [])
    if (
        redirect.scheme != "https"
        or redirect.netloc != redirect.hostname
        or query.get("cc_key") != [source.path.removeprefix("/")]
        or len(targets) != 1
        or urlsplit(targets[0]).scheme not in {"http", "https"}
    ):
        raise CongetError("Invalid VK short link destination")
    return targets[0]


def resolve_short_url(url: str) -> str:
    """Leave ordinary URLs untouched and stop before requesting the destination."""
    try:
        parts = urlsplit(url)
        if parts.hostname not in _SHORTENERS:
            return url

        seen = set()
        while True:
            if "\\" in url or any(
                c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url
            ):
                raise CongetError("Invalid characters in short link or redirect")
            key = parts._replace(fragment="", netloc=parts.netloc.lower())
            if key in seen:
                raise CongetError("Short link redirect loop")
            if parts.hostname in _SHORTENERS and len(seen) >= _MAX_REDIRECTS:
                raise CongetError(f"Short link exceeds {_MAX_REDIRECTS} redirects")
            addresses = _public_addresses(parts)
            if parts.hostname not in _SHORTENERS:
                return url
            seen.add(key)
            location = _redirect(parts, addresses)
            reference = urlsplit(location)
            if (
                any(ord(c) < 32 for c in location)
                or (reference.scheme and not reference.netloc)
                or (location.startswith("//") and not reference.netloc)
            ):
                raise CongetError("Invalid redirect Location")
            url = urljoin(url, location)
            if parts.hostname == "vk.cc":
                url = _vk_destination(parts, urlsplit(url)) or url
            parts = urlsplit(url)
    except (ValueError, OSError, HTTPException) as exc:
        raise CongetError(f"Cannot resolve short link: {exc}") from exc
