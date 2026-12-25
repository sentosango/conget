"""Analyze command for conget CLI."""

import logging
import sys
from typing import Annotated, List

import typer

from src.core import short_links
from src.core.exceptions import CongetError
from src.core.registry import get_fetchers, ordered_fetchers
from src.core.types import FetcherMatch

logger = logging.getLogger(__name__)


def complete_url(incomplete: str) -> List[str]:
    """Autocomplete function for URL argument - returns empty list to disable file completion."""
    return []


def analyze(
    urls: Annotated[
        list[str],
        typer.Argument(help="URLs to analyze", autocompletion=complete_url),
    ],
):
    """Execute the analyze command.

    Args:
        urls: URLs to analyze.
    """
    fetchers = get_fetchers()

    if not fetchers:
        print("No fetchers available")
        return

    failed = False
    for original_url in urls:
        try:
            url = short_links.resolve_short_url(original_url)
        except CongetError as e:
            print(f"Error resolving {original_url}: {e}", file=sys.stderr)
            failed = True
            continue

        print(f"\n{url}:")
        print("-" * len(url))

        matches = []
        for name, fetcher in ordered_fetchers(fetchers):
            if fetcher.can_fetch(url):
                matches.append(
                    FetcherMatch(
                        name=name,
                        is_special=fetcher.metadata.is_special,
                        supported_formats=fetcher.metadata.supported_formats,
                        description=fetcher.metadata.description,
                        config_options=fetcher.metadata.config_options,
                        priority=fetcher.metadata.priority,
                    )
                )

        if not matches:
            print("  No fetchers available for this URL")
            continue

        for match in matches:
            special_marker = " [SPECIAL]" if match.is_special else ""
            print(f"  {match.name}{special_marker}")
            print(f"    Formats: {', '.join(match.supported_formats)}")
            print(f"    Description: {match.description}")
            if match.config_options:
                print("    Options:")
                for option_name, option in match.config_options.items():
                    print(
                        f"      {option_name}: {option.description} (default: {repr(option.default)})"
                    )

    if failed:
        raise SystemExit(1)
