"""Bounded downloads of text-based web content."""

import re
from email.message import Message

import requests

from .exceptions import FetchError

_SUPPORTED = {
    "text/html",
    "application/xhtml+xml",
    "text/plain",
    "application/json",
    "text/markdown",
    "text/x-markdown",
    "application/xml",
    "text/xml",
    "text/csv",
}


def _check_headers(
    response: requests.Response, max_bytes: int, *, required: bool = False
) -> str:
    response.raise_for_status()
    if not 200 <= response.status_code < 300:
        raise FetchError(f"Unexpected HTTP status {response.status_code}")

    mime = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
    if not mime and required:
        raise FetchError("Missing Content-Type in GET response")
    if (
        mime
        and mime not in _SUPPORTED
        and not re.fullmatch(r"[a-z0-9.+_-]+/[a-z0-9.+_-]+\+json", mime)
    ):
        raise FetchError(f"Unsupported Content-Type: {mime}")

    length = response.headers.get("Content-Length")
    if length is not None:
        try:
            size = int(length)
        except ValueError as exc:
            raise FetchError(f"Invalid Content-Length: {length}") from exc
        if size < 0:
            raise FetchError(f"Invalid Content-Length: {length}")
        if size > max_bytes:
            raise FetchError(
                f"Content-Length {size} exceeds limit of {max_bytes} bytes"
            )
    return mime


def download_content(
    url: str, max_bytes: int = 10485760, no_ssl: bool = False, timeout: float = 30
) -> tuple[str, str]:
    """Return the final GET media type and text, counting bytes after decompression."""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise FetchError("max_bytes must be a positive integer")

    try:
        with requests.head(
            url, allow_redirects=True, verify=not no_ssl, timeout=timeout
        ) as head:
            # Some sites block HEAD even when they serve GET publicly.
            if head.status_code not in {403, 405, 501}:
                _check_headers(head, max_bytes)

        with requests.get(
            url, allow_redirects=True, verify=not no_ssl, timeout=timeout, stream=True
        ) as response:
            mime = _check_headers(response, max_bytes, required=True)
            body = bytearray()
            for chunk in response.iter_content(chunk_size=65536):
                if len(body) + len(chunk) > max_bytes:
                    raise FetchError(
                        f"Downloaded content exceeds limit of {max_bytes} bytes"
                    )
                body.extend(chunk)

            # requests defaults text/* to Latin-1 even without an explicit charset.
            message = Message()
            message["Content-Type"] = response.headers["Content-Type"]
            charset = message.get_content_charset() or "utf-8-sig"
            try:
                return mime, body.decode(charset)
            except (LookupError, UnicodeError, ValueError) as exc:
                raise FetchError(
                    f"Cannot decode {mime} with charset {charset}: {exc}"
                ) from exc
    except requests.RequestException as exc:
        raise FetchError(f"Web content download failed: {exc}") from exc
