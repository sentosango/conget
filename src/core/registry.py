"""Fetcher registry and loader.

This module provides functionality for loading and managing fetchers
through Python entry points.
"""

import logging
from typing import Any, Dict

from importlib.metadata import entry_points

from src.core.exceptions import PluginLoadError
from src.core.types import fetcher_sort_key

logger = logging.getLogger(__name__)


def get_fetchers() -> Dict[str, Any]:
    """Load all fetchers from entry-points.

    Returns:
        Dictionary mapping fetcher names to their classes.

    Raises:
        PluginLoadError: If a fetcher plugin fails to load.
    """
    logger.debug("Loading fetchers from entry-points")

    try:
        eps = entry_points(group="conget.fetchers")
    except TypeError:
        # Python < 3.10 compatibility
        eps = entry_points().get("conget.fetchers", [])

    fetchers = {}
    for ep in eps:
        logger.debug(f"Loading fetcher: {ep.name}")
        try:
            fetchers[ep.name] = ep.load()
        except Exception as e:
            logger.warning(f"Failed to load fetcher {ep.name}: {e}")
            raise PluginLoadError(
                f"Failed to load fetcher plugin '{ep.name}'",
                plugin_name=ep.name,
            ) from e

    logger.debug(f"Loaded {len(fetchers)} fetcher(s)")
    return fetchers


def ordered_fetchers(fetchers: Dict[str, Any]) -> list[tuple[str, Any]]:
    """Instantiate fetchers in the common auto-selection order."""
    instances = [(name, cls()) for name, cls in fetchers.items()]

    def sort_key(item):
        name, fetcher = item
        metadata = fetcher.metadata
        return fetcher_sort_key(name, metadata.is_special, metadata.priority)

    return sorted(instances, key=sort_key)


def select_best_fetcher(
    fetchers: Dict[str, Any], url: str, output_format: str | None = None
) -> str:
    """Select the best matching fetcher, preserving generic fallback behavior."""
    if not fetchers:
        raise ValueError("No fetchers available")
    for name, fetcher in ordered_fetchers(fetchers):
        metadata = fetcher.metadata
        if not metadata.is_special and name in ("default-defuddle", "default-trafilatura"):
            return name
        if (output_format is None or output_format in metadata.supported_formats) and fetcher.can_fetch(url):
            return name
    return next(iter(fetchers))
