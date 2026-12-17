"""Fetch posts embedded in a single public VK wall page."""

import json
import re
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import requests

from src.core.exceptions import FetchError, UnsupportedFormatError, ValidationError
from src.core.interfaces import BaseFetcher
from src.core.types import ConfigOption, FetcherMetadata, FetchResult

VK_URL = "https://vk.ru"
VK_WALL_API = "https://web.api.vk.ru/method/wall.get"
VK_WEB_PARAMS = {"v": "5.291", "client_id": "6287487", "vk_platform": "web2"}
WEB_TOKEN = re.compile(r'\bwebToken\s*:\s*(?=\{)')
VK_HOSTS = {"vk.ru", "vk.com", "m.vk.ru", "m.vk.com", "www.vk.ru", "www.vk.com"}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept-Language": "ru-RU,ru;q=0.9",
}
WALL_METHOD = re.compile(r'\{\s*"method"\s*:\s*"wall\.get"')
POST_KEY = re.compile(r"(-?[1-9][0-9]*)_([1-9][0-9]*)")


def _integer(value: Any) -> int | None:
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]+", value):
        try:
            return int(value)
        except ValueError:
            pass
    return None


def _post_ids(path: str) -> tuple[int, int] | None:
    path = path.removesuffix("/").removesuffix("/all")
    if path.startswith("wall"):
        match = POST_KEY.fullmatch(path[4:])
        if match:
            owner, post_id = map(_integer, match.groups())
            if owner is not None and post_id is not None:
                return owner, post_id
    return None


def _vk_targets(
    url: str,
) -> tuple[tuple[str, int | None] | None, tuple[int, int] | None]:
    """Resolve the wall in the path and the post selected directly or by w."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None, None
    if parts.scheme != "https" or parts.netloc.lower() not in VK_HOSTS:
        return None, None

    path = parts.path.removeprefix("/")
    post = None
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key.lower() == "z":
            return None, None
        if key.lower() == "w":
            if post is not None:
                return None, None
            post = _post_ids(value)
            if post is None:
                return None, None

    direct = _post_ids(path)
    if direct and post:
        return None, None
    path = path.removesuffix("/").lower()
    if direct or path in {"", "feed"}:
        post = direct or post
        if not post:
            return None, None
        return (f"wall{post[0]}", post[0]), post
    wall = _wall_path(path)
    return wall, post if wall else None


def _wall_path(path: str) -> tuple[str, int | None] | None:
    """Return the VK path and signed wall owner, if known before fetching."""
    wall = re.fullmatch(r"wall(-?[1-9][0-9]*)", path)
    if wall:
        return path, _integer(wall[1])
    profile = re.fullmatch(r"id([1-9][0-9]*)", path)
    if profile:
        return f"wall{profile[1]}", int(profile[1])
    group = re.fullmatch(r"(?:club|public|event)([1-9][0-9]*)", path)
    if group:
        return path, _integer(f"-{group[1]}")
    if (
        re.fullmatch(r"[a-z][a-z0-9_.]*", path)
        and not re.match(
            r"(?:wall|videos?|video_playlist|clips?|photos?|albums?)(?:$|-?[0-9])",
            path,
        )
        and not re.fullmatch(r"id[0-9]+", path)
        and path not in {"w", "login", "feed", "join", "im"}
    ):
        return path, None
    return None


def _date(value: Any) -> datetime | None:
    seconds = _integer(value)
    if seconds is not None:
        try:
            return datetime.fromtimestamp(seconds, UTC)
        except (OverflowError, OSError, ValueError):
            pass
    return None


def _since(value: Any) -> datetime | None:
    if value == "":
        return None
    date = _date(value)
    if date is not None:
        return date
    if isinstance(value, str) and _integer(value) is None:
        try:
            date = datetime.fromisoformat(value)
            return (
                date.replace(tzinfo=UTC)
                if date.tzinfo is None
                else date.astimezone(UTC)
            )
        except (OverflowError, ValueError):
            pass
    raise ValidationError("since must be an ISO 8601 date/time or Unix seconds")


class _LegacyPosts(HTMLParser):
    """Read the post wrapper and its embedded PostContentContainer item."""

    def __init__(self) -> None:
        super().__init__()
        self.items: list[dict[str, Any]] = []
        self._post: tuple[int, int] | None = None
        self._depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "div":
            return
        attributes = dict(attrs)
        key = POST_KEY.fullmatch(attributes.get("data-post-id") or "")
        if key and attributes.get("data-testid") == "post":
            owner, post_id = map(int, key.groups())
            self._post = owner, post_id
            self._depth = 1
        elif self._post is not None:
            self._depth += 1
        if (
            self._post is None
            or "PostContentContainer" not in (attributes.get("class") or "").split()
        ):
            return
        try:
            item = json.loads(attributes.get("data-exec") or "")[
                "PostContentContainer/init"
            ]["item"]
        except (TypeError, KeyError, ValueError):
            return
        if isinstance(item, dict):
            owner, post_id = self._post
            if (
                _integer(item.get("owner_id", owner)) == owner
                and _integer(item.get("id", post_id)) == post_id
            ):
                text = item.get("text", "")
                if isinstance(text, str):
                    text = re.sub(
                        r"<(script|style)\b[^>]*>.*?</\1>", "", text, flags=re.I | re.S
                    )
                    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
                    text = unescape(re.sub(r"<[^>]+>", "", text))
                self.items.append(
                    {**item, "owner_id": owner, "id": post_id, "text": text}
                )

    def handle_endtag(self, tag: str) -> None:
        if tag == "div" and self._depth:
            self._depth -= 1
            if not self._depth:
                self._post = None


def _wall_response(
    source: str, expected_owner: int | None
) -> tuple[int, dict[str, Any]]:
    """Read the embedded wall.get result or fall back to older post wrappers."""
    decoder = json.JSONDecoder()
    for match in WALL_METHOD.finditer(source):
        try:
            payload, _ = decoder.raw_decode(source, match.start())
        except json.JSONDecodeError:
            continue
        request = payload.get("request")
        response = payload.get("response")
        if not isinstance(request, dict) or not isinstance(response, dict):
            continue
        owner = _integer(request.get("domain", request.get("owner_id")))
        if not owner:
            continue
        # Only explicit wall URLs can select personal walls.
        if expected_owner is None and owner > 0:
            continue
        if expected_owner is not None and owner != expected_owner:
            continue
        items = response.get("items")
        count = _integer(response.get("count"))
        if (
            "error" not in response
            and "error_code" not in response
            and isinstance(items, list)
            and ("count" not in response or (count is not None and count >= 0))
            and ((count == 0 and not items) or (count != 0 and items))
        ):
            return owner, response

    legacy = _LegacyPosts()
    legacy.feed(source)
    owners = {item["owner_id"] for item in legacy.items}
    if expected_owner is not None and expected_owner in owners:
        return expected_owner, {"items": legacy.items}
    if expected_owner is None and len(owners) == 1:
        owner = owners.pop()
        if owner < 0:
            return owner, {"items": legacy.items}
    raise FetchError("VK did not return a readable public wall")


def _author_names(response: dict[str, Any]) -> dict[int, str]:
    names = {}
    for field in ("profiles", "groups"):
        entries = response.get(field)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            author_id = _integer(entry.get("id"))
            if author_id is None or author_id <= 0:
                continue
            if field == "groups":
                name = entry.get("name")
                author_id = -author_id
            else:
                name = " ".join(
                    entry[key]
                    for key in ("first_name", "last_name")
                    if isinstance(entry.get(key), str)
                )
            if isinstance(name, str) and name.strip():
                names[author_id] = name.strip()
    return names


def _guest_token(value: Any) -> str | None:
    if isinstance(value, str) and len(value) <= 4096 and re.fullmatch(
        r"anonym\.[A-Za-z0-9_.-]+", value
    ):
        return value
    return None


def _page_cursor(value: Any) -> str | None:
    if isinstance(value, str) and 0 < len(value) <= 512 and value.isprintable():
        return value
    return None


def _wall_context(source: str) -> dict[str, Any]:
    for match in WEB_TOKEN.finditer(source):
        try:
            payload, _ = json.JSONDecoder().raw_decode(source, match.end())
        except json.JSONDecodeError:
            continue
        token = _guest_token(payload.get("access_token"))
        expires_at = _integer(payload.get("expired_at"))
        if payload.get("is_anonym") is True and token and expires_at is not None:
            return {"token": token, "expires_at": expires_at}
    return {}


def _next_wall_page(
    value: Any, path: str, expected_owner: int | None
) -> tuple[int, dict[str, Any], dict[str, Any]]:
    if not isinstance(value, dict):
        raise ValidationError("VK continuation must be an object from the previous response")
    owner = _integer(value.get("owner_id"))
    cursor = _page_cursor(value.get("cursor"))
    token = _guest_token(value.get("token"))
    expires_at = _integer(value.get("expires_at"))
    if not owner or not cursor or not token or expires_at is None:
        raise ValidationError("Invalid VK continuation object")
    if (expected_owner is not None and expected_owner != owner) or (
        expected_owner is None and (owner > 0 or value.get("path") != path)
    ):
        raise ValidationError("VK continuation belongs to a different wall")
    if expires_at <= datetime.now(UTC).timestamp():
        raise ValidationError("VK continuation expired; request the first page again")
    try:
        page = requests.post(
            VK_WALL_API,
            params=VK_WEB_PARAMS,
            headers=HEADERS,
            data={
                "domain": owner, "start_from": cursor, "count": 10,
                "filter": "all", "extended": "1", "access_token": token,
            },
            timeout=45,
            allow_redirects=False,
        )
        page.raise_for_status()
        if page.status_code != 200:
            raise FetchError("Unexpected HTTP status for VK continuation")
        payload = page.json()
    except (requests.RequestException, ValueError):
        raise FetchError("Failed to fetch next VK wall page") from None
    if not isinstance(payload, dict):
        raise FetchError("VK returned an unreadable continuation response")
    if "error" in payload:
        error = payload["error"]
        code = _integer(error.get("error_code")) if isinstance(error, dict) else None
        raise FetchError(f"VK rejected the continuation (code {code})" if code else "VK rejected the continuation")
    response = payload.get("response")
    if not isinstance(response, dict) or not isinstance(response.get("items"), list):
        raise FetchError("VK did not return posts for the next wall page")
    return owner, response, {"token": token, "expires_at": expires_at}


class VKWallFetcher(BaseFetcher):
    """Extract one public VK page with no account login."""

    request_only_options = frozenset({"continuation"})

    @property
    def metadata(self) -> FetcherMetadata:
        return FetcherMetadata(
            name="vk-wall",
            description="Fetch posts from one public VK wall page",
            is_special=True,
            supported_formats=["markdown", "text", "json"],
            config_options={
                "limit": ConfigOption(
                    default=20, description="Maximum number of posts"
                ),
                "continuation": ConfigOption(
                    default=None, description="Continuation object from the preceding JSON response"
                ),
                "since": ConfigOption(
                    default="",
                    description="Return posts strictly after ISO 8601 (UTC if no timezone) or Unix seconds",
                ),
            },
        )

    def can_fetch(self, url: str) -> bool:
        """Recognize wall and community links without making a request."""
        return _vk_targets(url)[0] is not None

    def fetch_with_cache(
        self, url: str, output_format: str, cache_ttl: int = 0,
        fetch_options: dict[str, Any] | None = None,
    ) -> FetchResult:
        # JSON can contain a short-lived guest token; continuation always needs a fresh page.
        if output_format == "json" or (
            isinstance(fetch_options, dict) and "continuation" in fetch_options
        ):
            return self.fetch(url, output_format, fetch_options)
        return super().fetch_with_cache(url, output_format, cache_ttl, fetch_options)

    def fetch(
        self, url: str, output_format: str, fetch_options: dict[str, Any] | None = None
    ) -> FetchResult:
        """Filter the public page in VK order, including any pinned post."""
        metadata = self.metadata
        if output_format not in metadata.supported_formats:
            raise UnsupportedFormatError(
                f"Unsupported format: {output_format}",
                output_format,
                metadata.supported_formats,
            )
        target, _ = _vk_targets(url)
        if target is None:
            raise ValidationError(f"Invalid VK wall URL: {url}")
        if fetch_options is not None and not isinstance(fetch_options, dict):
            raise ValidationError("VK wall options must be a JSON object")
        options = fetch_options or {}
        if options.keys() - metadata.config_options.keys():
            raise ValidationError("VK wall options must use limit, since or continuation")
        limit = options.get("limit", metadata.config_options["limit"].default)
        if type(limit) is not int or limit <= 0:
            raise ValidationError("limit must be a positive integer")
        since = _since(options.get("since", metadata.config_options["since"].default))

        path, expected_owner = target
        continuing = "continuation" in options
        if continuing:
            owner, response, context = _next_wall_page(options["continuation"], path, expected_owner)
        else:
            try:
                page = requests.get(f"{VK_URL}/{path}", headers=HEADERS, timeout=45, allow_redirects=False)
                page.raise_for_status()
                if page.status_code != 200:
                    raise FetchError("Unexpected HTTP status for public VK wall")
            except requests.RequestException:
                raise FetchError("Failed to fetch VK wall") from None
            owner, response = _wall_response(page.text, expected_owner)
            context = _wall_context(page.text) if output_format == "json" else {}
        canonical_url = f"{VK_URL}/wall{owner}"
        authors = _author_names(response)
        seen: set[int] = set()
        posts = []
        unreadable = False
        for item in response["items"]:
            if not isinstance(item, dict) or _integer(item.get("owner_id")) != owner:
                unreadable = True
                continue
            post_id = _integer(item.get("id"))
            text = item.get("text", "")
            if post_id is None or post_id <= 0 or not isinstance(text, str):
                unreadable = True
                continue
            if post_id in seen:
                continue
            seen.add(post_id)
            date = _date(item.get("date"))
            if since is not None and (date is None or date <= since):
                continue
            posts.append(
                {
                    "id": post_id,
                    "url": f"{canonical_url}_{post_id}",
                    "text": text,
                    "date": date.isoformat().replace("+00:00", "Z") if date else None,
                    "author": authors.get(_integer(item.get("from_id")) or 0),
                    "is_pinned": item.get("is_pinned") is True
                    or _integer(item.get("is_pinned")) == 1,
                }
            )
        if unreadable and not seen:
            raise FetchError("VK did not return readable posts for this wall")
        complete = (
            not continuing
            and not unreadable
            and _integer(response.get("count")) == len(seen)
            and len(posts) <= limit
        )
        data = {"url": canonical_url, "posts": posts[:limit], "complete": complete}
        if output_format == "json":
            next_cursor = _page_cursor(response.get("next_from"))
            truncated = unreadable or len(posts) > limit
            if (
                not truncated and next_cursor and context
                and context["expires_at"] > datetime.now(UTC).timestamp()
                and (not continuing or next_cursor != options["continuation"]["cursor"])
            ):
                data["continuation"] = {
                    "path": path, "owner_id": owner,
                    "cursor": next_cursor, **context,
                }
                data["pagination_status"] = "more"
            else:
                data["continuation"] = None
                end = complete or (
                    continuing and "next_from" in response and response["next_from"] in (None, "")
                )
                data["pagination_status"] = "end" if end and not truncated else "unavailable"
        return FetchResult(
            content=self._format_output(data, output_format),
            url=canonical_url,
            output_format=output_format,
            fetcher_name=metadata.name,
            metadata=data,
        )

    def _format_output(self, data: dict[str, Any], output_format: str) -> str:
        if output_format == "json":
            return json.dumps(data, ensure_ascii=False, indent=2)

        markdown = output_format == "markdown"
        lines = ["# VK wall" if markdown else "VK wall", "", data["url"]]
        if not data["complete"]:
            lines.extend(
                ["", "Incomplete results. Only posts from one page are available."]
            )
        for post in data["posts"]:
            heading = f"Post {post['id']}"
            if post["is_pinned"]:
                heading += " (pinned)"
            if markdown:
                heading = f"## [{heading}]({post['url']})"
            lines.extend(["", heading])
            if not markdown:
                lines.append(post["url"])
            lines.extend(value for value in (post["date"], post["author"]) if value)
            if post["text"]:
                lines.extend(["", post["text"]])
        return "\n".join(lines)


def cli() -> None:
    """Entry point for the VK wall console script."""
    VKWallFetcher.run_cli(url_help="Public VK wall URL")


if __name__ == "__main__":
    cli()
