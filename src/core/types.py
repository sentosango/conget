"""Typed data structures for Conget.

This module provides dataclass definitions for type-safe data handling
throughout the Conget application.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .exceptions import ValidationError


@dataclass
class ConfigOption:
    """Represents a configuration option for a fetcher.

    Attributes:
        default: Default value for the option
        description: Human-readable description of the option
    """

    default: Any
    description: str

    def __post_init__(self):
        """Validate that description is not empty."""
        if not self.description:
            raise ValidationError("ConfigOption description cannot be empty")


@dataclass
class FetcherMetadata:
    """Represents metadata about a fetcher.

    Attributes:
        name: Unique name of the fetcher
        description: Human-readable description of what the fetcher does
        is_special: Whether this is a specialized fetcher (vs generic)
        supported_formats: List of output formats the fetcher supports
        config_options: Dictionary mapping option names to ConfigOption instances
        priority: Higher values are preferred within the same selection group
    """

    name: str
    description: str
    is_special: bool
    supported_formats: List[str]
    config_options: Dict[str, ConfigOption] = field(default_factory=dict)
    priority: int = 0

    def __post_init__(self):
        """Validate metadata fields."""
        if not self.name:
            raise ValidationError("FetcherMetadata name cannot be empty")
        if not self.supported_formats:
            raise ValidationError(
                "FetcherMetadata must have at least one supported format"
            )


@dataclass
class FetchResult:
    """Represents the result of a fetch operation.

    Attributes:
        content: The fetched content as a string
        url: The URL that was fetched
        output_format: The format of the content (must be in SUPPORTED_FORMATS)
        metadata: Optional dictionary of additional metadata
        fetcher_name: Optional name of the fetcher that produced this result
    """

    content: str
    url: str
    output_format: str
    metadata: Optional[Dict[str, Any]] = None
    fetcher_name: Optional[str] = None

    # Supported formats constant
    SUPPORTED_FORMATS = ["html", "markdown", "text", "xmltei", "json", "csv"]

    def __post_init__(self):
        """Validate that format is supported."""
        if self.output_format not in self.SUPPORTED_FORMATS:
            raise ValidationError(
                f"Unsupported format: {self.output_format}. "
                f"Supported: {', '.join(self.SUPPORTED_FORMATS)}"
            )


@dataclass
class FetcherMatch:
    """Represents a fetcher that can handle a URL.

    Attributes:
        name: Name of the fetcher
        is_special: Whether this is a specialized fetcher
        supported_formats: List of formats this fetcher supports
        description: Description of the fetcher
        config_options: Dictionary mapping option names to ConfigOption instances
        priority: Higher values are preferred within the same selection group
    """

    name: str
    is_special: bool
    supported_formats: List[str]
    description: str
    config_options: Dict[str, ConfigOption] = field(default_factory=dict)
    priority: int = 0

    def __lt__(self, other: "FetcherMatch") -> bool:
        """Sort by selection group, descending priority, then name.

        Args:
            other: Another FetcherMatch to compare with

        Returns:
            True if this match should come before the other
        """
        return fetcher_sort_key(self.name, self.is_special, self.priority) < fetcher_sort_key(
            other.name, other.is_special, other.priority
        )


def fetcher_sort_key(name: str, is_special: bool, priority: int) -> tuple[int, int, str]:
    """Keep the established fallback order; rank other fetchers within their group."""
    group = 0 if is_special else {"default-defuddle": 2, "default-trafilatura": 3}.get(name, 1)
    return (group, -priority, name)
