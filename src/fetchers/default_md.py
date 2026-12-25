"""Default markdown fetcher for direct .md URLs.

This module provides the DefaultMdFetcher class for fetching markdown files
directly from URLs ending with .md extension.
"""

import logging
import re
from email.message import EmailMessage
from typing import Any, Dict

import requests

from src.core.exceptions import FetchError, UnsupportedFormatError
from src.core.interfaces import BaseFetcher
from src.core.types import ConfigOption, FetcherMetadata, FetchResult

from src.core.web_content import download_content
from src.fetchers._web import MAX_BYTES

logger = logging.getLogger(__name__)

# Pattern for markdown file URLs
MD_URL_PATTERN = re.compile(r"\.md$", re.IGNORECASE)

# Acceptable Content-Type values for markdown files
MD_CONTENT_TYPES = ("text/markdown", "text/plain", "text/x-markdown")


class DefaultMdFetcher(BaseFetcher):
    """Fetcher for markdown files from direct URLs.

    This fetcher handles URLs that directly point to markdown files (.md extension).
    It returns the content as-is without any HTML parsing.
    """

    @property
    def metadata(self) -> FetcherMetadata:
        """Return fetcher metadata with all configuration options."""
        return FetcherMetadata(
            name="default-md",
            description="Fetcher for direct markdown file URLs (.md)",
            is_special=False,
            supported_formats=["markdown", "text"],
            config_options={
                "max_bytes": MAX_BYTES,
                "timeout": ConfigOption(
                    default=30, description="Request timeout in seconds"
                ),
                "no_ssl": ConfigOption(
                    default=False, description="Disable SSL verification"
                ),
            },
        )

    def can_fetch(self, url: str) -> bool:
        """Check if this fetcher can handle the URL.

        First checks if the URL ends with .md extension, then verifies
        that the server returns a text/markdown or text/plain content type
        via a HEAD request.

        Args:
            url: The URL to check

        Returns:
            True if URL ends with .md extension and content type is acceptable
        """
        if not MD_URL_PATTERN.search(url):
            return False

        try:
            response = requests.head(url, timeout=10, allow_redirects=True)
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            # Using EmailMessage for more precise MIME type detection than substring matching.
            msg = EmailMessage()
            msg["Content-Type"] = content_type
            return msg.get_content_type() in MD_CONTENT_TYPES
        except requests.RequestException:
            return False

    def fetch(
        self, url: str, output_format: str, fetch_options: Dict[str, Any] | None = None
    ) -> FetchResult:
        """Fetch markdown content from the URL.

        Args:
            url: The URL to fetch from
            output_format: The output format (markdown, text)
            fetch_options: Optional configuration options

        Returns:
            FetchResult containing the fetched content

        Raises:
            UnsupportedFormatError: If the format is not supported
            HTTPError: If an HTTP error occurs
            FetchError: If fetching fails
        """
        if output_format not in self.metadata.supported_formats:
            raise UnsupportedFormatError(
                message=f"Unsupported format: {output_format}. Supported: {self.metadata.supported_formats}",
                output_format=output_format,
                supported=self.metadata.supported_formats,
            )

        logger.info(f"Fetching markdown file: {url}")

        timeout = fetch_options.get("timeout", 30) if fetch_options else 30
        no_ssl = fetch_options.get("no_ssl", False) if fetch_options else False

        mime, content = download_content(
            url, timeout=timeout, no_ssl=no_ssl,
            max_bytes=(fetch_options or {}).get("max_bytes", MAX_BYTES.default),
        )
        if mime not in MD_CONTENT_TYPES:
            raise FetchError(f"Expected Markdown, received {mime}")

        return FetchResult(
            content=content,
            url=url,
            output_format=output_format,
            fetcher_name=self.metadata.name,
        )


def cli():
    """Entry point for console script."""
    DefaultMdFetcher.run_cli()


if __name__ == "__main__":
    cli()
