"""Shared download and non-HTML handling for generic web fetchers."""

from typing import Any

from src.core.content_formats import format_content
from src.core.types import ConfigOption, FetchResult
from src.core.web_content import download_content

MAX_BYTES = ConfigOption(
    default=10 * 1024 * 1024, description="Maximum response size in bytes"
)


def fetch_document(
    url: str, output_format: str, fetcher_name: str, options: dict[str, Any] | None
) -> str | FetchResult:
    """Return HTML for extraction or a finished result for other media types."""
    options = options or {}
    mime, body = download_content(
        url,
        max_bytes=options.get("max_bytes", MAX_BYTES.default),
        no_ssl=options.get("no_ssl", False),
        timeout=options.get("timeout", 30),
    )
    if mime in ("text/html", "application/xhtml+xml"):
        return body
    return FetchResult(
        content=format_content(
            body, mime, output_format, url, options.get("only_metadata", False)
        ),
        url=url,
        output_format=output_format,
        fetcher_name=fetcher_name,
        metadata={"content_type": mime},
    )
