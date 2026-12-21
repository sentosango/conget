"""Fetch a single public VK wall post."""

import json
import re
from typing import Any

import requests

from src.core.exceptions import FetchError, UnsupportedFormatError, ValidationError
from src.core.interfaces import BaseFetcher
from src.core.types import FetcherMetadata, FetchResult
from src.fetchers.vk_wall import (
    HEADERS,
    VK_URL,
    _author_names,
    _date,
    _deleted,
    _integer,
    _LegacyPosts,
    _legacy_reposts,
    _original_lines,
    _repost_fields,
    _vk_targets,
)

POST_METHOD = re.compile(r'\{\s*"method"\s*:\s*"wall\.getById"')


class _LegacyPost(_LegacyPosts):
    def __init__(self, owner: int, post_id: int) -> None:
        super().__init__()
        self.post_key = f"{owner}_{post_id}"
        self.author: str | None = None
        self._author_link = False
        self._name_depth = 0
        self._name_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        super().handle_starttag(tag, attrs)
        if tag not in {"a", "span"} or self.author is not None:
            return
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "a":
            self._author_link = (
                attributes.get("data-post-id") == self.post_key
                and "PostHeaderTitle__authorLink" in classes
            )
        elif self._name_depth:
            self._name_depth += 1
        elif self._author_link and "PostHeaderTitle__authorName" in classes:
            self._name_depth = 1
            self._name_parts.clear()

    def handle_data(self, data: str) -> None:
        if self._name_depth:
            self._name_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        super().handle_endtag(tag)
        if tag == "a":
            self._author_link = False
            self._name_depth = 0
        elif tag == "span" and self._name_depth:
            self._name_depth -= 1
            if not self._name_depth:
                self.author = "".join(self._name_parts).strip() or None


def _matching_post(items: list[Any], owner: int, post_id: int) -> dict[str, Any] | None:
    for item in items:
        if (
            isinstance(item, dict)
            and _integer(item.get("owner_id")) == owner
            and _integer(item.get("id")) == post_id
        ):
            return item
    return None


def _read_post(
    source: str, owner: int, post_id: int
) -> tuple[dict[str, Any], str | None, dict[int, str]]:
    decoder = json.JSONDecoder()
    for match in POST_METHOD.finditer(source):
        try:
            payload, _ = decoder.raw_decode(source, match.start())
        except json.JSONDecodeError:
            continue
        response = payload.get("response")
        if not isinstance(response, dict) or {"error", "error_code"} & response.keys():
            continue
        items = response.get("items")
        if isinstance(items, list):
            item = _matching_post(items, owner, post_id)
            if item is not None:
                authors = _author_names(response)
                return item, authors.get(_integer(item.get("from_id")) or 0), authors

    legacy = _LegacyPost(owner, post_id)
    legacy.feed(source)
    item = _matching_post(legacy.items, owner, post_id)
    if item is not None:
        return item, legacy.author, {}
    raise FetchError("VK did not return the requested public post")


class VKPostFetcher(BaseFetcher):
    """Extract a public VK post without an API token."""

    cache_version = 2

    @property
    def metadata(self) -> FetcherMetadata:
        return FetcherMetadata(
            name="vk-post",
            description="Fetch a single public VK wall post",
            is_special=True,
            supported_formats=["markdown", "text", "json"],
        )

    def can_fetch(self, url: str) -> bool:
        return _vk_targets(url)[1] is not None

    def fetch(
        self, url: str, output_format: str, fetch_options: dict[str, Any] | None = None
    ) -> FetchResult:
        metadata = self.metadata
        if output_format not in metadata.supported_formats:
            raise UnsupportedFormatError(
                f"Unsupported format: {output_format}",
                output_format,
                metadata.supported_formats,
            )
        _, target = _vk_targets(url)
        if target is None:
            raise ValidationError(f"Invalid VK post URL: {url}")

        owner, post_id = target
        canonical_url = f"{VK_URL}/wall{owner}_{post_id}"
        try:
            page = requests.get(canonical_url, headers=HEADERS, timeout=45)
            page.raise_for_status()
        except requests.RequestException as exc:
            raise FetchError(f"Failed to fetch VK post: {exc}") from exc

        item, author, authors = _read_post(page.text, owner, post_id)
        if _deleted(item):
            raise FetchError("VK post was deleted")
        fallback = _legacy_reposts(page.text).get((owner, post_id))
        repost = _repost_fields(item, authors, fallback)
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            if not repost["is_repost"]:
                raise FetchError("VK post has no readable text")
            text = ""
        date = _date(item.get("date"))
        data = {
            "id": post_id,
            "owner_id": owner,
            "url": canonical_url,
            "text": text,
            "author": author,
            "date": date.isoformat().replace("+00:00", "Z") if date else None,
            **repost,
        }
        if output_format == "json":
            content = json.dumps(data, ensure_ascii=False, indent=2)
        else:
            link = (
                f"# [VK post]({canonical_url})"
                if output_format == "markdown"
                else canonical_url
            )
            lines = [
                link,
                *(value for value in (author, data["date"]) if value),
            ]
            if text:
                lines.extend(["", text])
            lines.extend(_original_lines(data["original"], output_format == "markdown"))
            content = "\n".join(lines)
        return FetchResult(
            content=content,
            url=canonical_url,
            output_format=output_format,
            fetcher_name=metadata.name,
            metadata=data,
        )


def cli() -> None:
    """Entry point for the VK post console script."""
    VKPostFetcher.run_cli(url_help="Public VK post URL")


if __name__ == "__main__":
    cli()
