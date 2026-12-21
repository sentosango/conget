"""Read one page of a public Telegram channel without signing in."""

import json
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from src.core.exceptions import (
    FetchError,
    HTTPError,
    RateLimitError,
    UnsupportedFormatError,
    ValidationError,
)
from src.core.interfaces import BaseFetcher
from src.core.types import ConfigOption, FetcherMetadata, FetchResult
from src.fetchers._telegram_message import (
    TELEGRAM, extract_forwarded_from, extract_message_text, format_message,
)

CHANNEL_URL = re.compile(r"https?://(?:www\.)?t\.me/(?:s/)?([a-zA-Z0-9_]+)/?")
OLDER_PAGE = re.compile(r"/s/([a-zA-Z0-9_]+)\?before=([1-9][0-9]*)")
SERVICE_PATHS = frozenset({"s", "c", "joinchat", "share", "proxy", "socks", "login",
                           "addstickers", "addemoji", "addlist", "setlanguage", "boost"})


def _channel_name(url: str) -> str | None:
    match = CHANNEL_URL.fullmatch(url)
    if match and match[1].lower() not in SERVICE_PATHS:
        return match[1].lower()
    return None


def _cursor_url(value: str, channel: str) -> str:
    """Allow only the given channel's public older-page URL."""
    try:
        parsed = urlsplit(value)
    except ValueError as exc:
        raise ValidationError("Invalid Telegram continuation URL") from exc
    match = OLDER_PAGE.fullmatch(f"{parsed.path}?{parsed.query}")
    if (
        parsed.scheme != "https" or parsed.netloc != "t.me" or parsed.fragment
        or not match or match[1].lower() != channel
    ):
        raise ValidationError("Telegram continuation must be an older page of this channel")
    return f"{TELEGRAM}/s/{channel}?before={match[2]}"


def _retry_after(value: str) -> int | None:
    value = value.strip()
    if re.fullmatch(r"[0-9]{1,12}", value):
        return int(value)
    try:
        when = parsedate_to_datetime(value)
        if when.tzinfo is not None:
            return max(0, int((when - datetime.now(UTC)).total_seconds()))
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def _fetch_page(url: str) -> str:
    try:
        response = requests.get(url, timeout=30, allow_redirects=False)
    except requests.RequestException as exc:
        raise FetchError("Failed to fetch public Telegram channel") from exc
    if response.status_code == 429:
        raise RateLimitError(_retry_after(response.headers.get("Retry-After", "")))
    if response.status_code != 200:
        raise HTTPError("Telegram did not return a public channel page", response.status_code)
    return response.text


def _parse_page(page: str, channel: str, page_url: str) -> dict:
    soup = BeautifulSoup(page, "html.parser")
    history = soup.select_one(".tgme_channel_history")
    if history is None:
        raise FetchError("Telegram did not return a recognizable channel history")

    posts = []
    seen = set()
    for message in history.select(".tgme_widget_message[data-post]"):
        owner, _, post_id = message["data-post"].partition("/")
        if owner.lower() != channel or not re.fullmatch(r"[1-9][0-9]*", post_id):
            raise FetchError("Telegram channel page contains an invalid post identifier")
        if post_id in seen:
            continue
        time = message.select_one(".tgme_widget_message_date time[datetime]")
        if time is None:
            raise FetchError(f"Telegram post {post_id} has no publication date")
        try:
            published = datetime.fromisoformat(time["datetime"])
            if published.tzinfo is None:
                raise ValueError("missing time zone")
        except ValueError as exc:
            raise FetchError(f"Telegram post {post_id} has an invalid publication date") from exc

        text = extract_message_text(message)
        unavailable = message.select_one(
            ".tgme_widget_message_unsupported, .tgme_widget_message_fullscreen"
        ) or any(
            link.get_text(" ", strip=True).lower() == "view in telegram"
            for link in message.select("a")
        )
        forwarded_from = extract_forwarded_from(message)
        posts.append({
            "id": int(post_id),
            "url": f"{TELEGRAM}/{channel}/{post_id}",
            "date": published.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "text": text or None,
            "content_status": "available" if text else
                              "unavailable" if unavailable else "no_text",
            "is_forwarded": forwarded_from is not None,
            "forwarded_from": forwarded_from,
        })
        seen.add(post_id)

    if not posts:
        raise FetchError("Telegram channel history contains no recognizable posts")

    continuation = None
    older = history.select_one("a.tme_messages_more[data-before][href]")
    if older is not None:
        try:
            continuation = _cursor_url(urljoin(page_url, older["href"]), channel)
        except ValidationError as exc:
            raise FetchError("Telegram returned an invalid older-page link") from exc
        if continuation == page_url:
            raise FetchError("Telegram returned the same page as its continuation")

    return {"url": f"{TELEGRAM}/{channel}", "posts": posts, "continuation": continuation}


class TelegramFeedFetcher(BaseFetcher):
    """Fetch structured posts from one page of a public channel."""

    cache_version = 3
    request_only_options = frozenset({"continuation"})

    @property
    def metadata(self) -> FetcherMetadata:
        return FetcherMetadata(
            name="telegram-feed",
            description="Fetch posts from one public Telegram channel page",
            is_special=True,
            supported_formats=["markdown", "text", "json"],
            config_options={"continuation": ConfigOption(
                default=None, description="Older-page URL from the previous response"
            )},
        )

    def can_fetch(self, url: str) -> bool:
        return _channel_name(url) is not None

    def fetch(self, url: str, output_format: str, fetch_options: dict | None = None) -> FetchResult:
        metadata = self.metadata
        if output_format not in metadata.supported_formats:
            raise UnsupportedFormatError(
                f"Unsupported format: {output_format}", output_format, metadata.supported_formats
            )
        channel = _channel_name(url)
        if channel is None:
            raise ValidationError("Expected a public Telegram channel URL")
        if fetch_options is not None and not isinstance(fetch_options, dict):
            raise ValidationError("Telegram channel options must be a JSON object")
        options = fetch_options or {}
        if options.keys() - metadata.config_options.keys():
            raise ValidationError("Unknown Telegram channel option")

        page_url = f"{TELEGRAM}/s/{channel}"
        if "continuation" in options:
            continuation = options["continuation"]
            if not isinstance(continuation, str):
                raise ValidationError("Telegram continuation must be an older-page URL")
            page_url = _cursor_url(continuation, channel)
        data = _parse_page(_fetch_page(page_url), channel, page_url)
        return FetchResult(
            content=self._format_output(data, output_format),
            url=data["url"],
            output_format=output_format,
            fetcher_name=metadata.name,
            metadata=data,
        )

    def _format_output(self, data: dict, output_format: str) -> str:
        if output_format == "json":
            return json.dumps(data, ensure_ascii=False, indent=2)
        plain = output_format == "text"
        header = "Telegram channel" if plain else "# Telegram channel"
        channel = data["url"].rsplit("/", 1)[-1]
        blocks = []
        for post in data["posts"]:
            body = post["text"] or (
                "Not available in the web preview." if post["content_status"] == "unavailable"
                else "No text in this post."
            )
            blocks.append(format_message(
                channel=channel, url=post["url"], date=post["date"],
                source=post["forwarded_from"], text=body, plain=plain,
            ))
        separator = "\n\n" if plain else "\n\n---\n\n"
        sections = [f"{header}\n{data['url']}", separator.join(blocks)]
        if data["continuation"]:
            sections.append(f"Older posts: {data['continuation']}")
        return "\n\n".join(sections)


def cli() -> None:
    TelegramFeedFetcher.run_cli(url_help="Public Telegram channel URL (t.me/channel)")


if __name__ == "__main__":
    cli()
