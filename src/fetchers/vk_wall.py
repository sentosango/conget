"""Fetch posts embedded in a single public VK wall page."""

import json
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import ceil
from html import unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import requests
from bs4 import BeautifulSoup

from src.core.exceptions import FetchError, RateLimitError, UnsupportedFormatError, ValidationError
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


def _raise_for_wall_status(page: requests.Response) -> None:
    if page.status_code == 429:
        value = page.headers.get("Retry-After", "").strip()
        seconds = None
        if value:
            try:
                if re.fullmatch(r"[0-9]+", value):
                    seconds = int(value)
                else:
                    retry_at = parsedate_to_datetime(value)
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=UTC)
                    seconds = max(0, ceil((retry_at - datetime.now(UTC)).total_seconds()))
            except (TypeError, ValueError, OverflowError):
                pass
        raise RateLimitError(seconds)
    page.raise_for_status()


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


def _legacy_text(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    value = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", value, flags=re.I | re.S)
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
    return unescape(re.sub(r"<[^>]+>", "", value))


def _legacy_reposts(source: str) -> dict[tuple[int, int], dict[str, Any]]:
    """Read original cards in the older HTML layout without following links."""
    if "post_copy" not in source and "copy_quote" not in source:
        return {}
    soup = BeautifulSoup(source, "html.parser")
    found = {}
    for wrapper in soup.select('[data-testid="post"][data-post-id]'):
        key = POST_KEY.fullmatch(wrapper["data-post-id"])
        if key is None:
            continue
        quote = wrapper.select_one(".copy_quote")
        if quote is not None and quote.find_parent(attrs={"data-testid": "post"}) is not wrapper:
            quote = None
        if quote is None and "post_copy" not in wrapper.get("class", []):
            continue

        original = {}
        if quote is not None:
            header = quote.select_one(".CopyPost__authorLink[data-post-id][data-parent-post-id]")
            linked_key = (
                POST_KEY.fullmatch(header["data-post-id"])
                if header is not None and header["data-parent-post-id"] == key[0] else None
            )
            if linked_key:
                original.update(owner_id=int(linked_key[1]), id=int(linked_key[2]))
                original["author"] = header.get_text(" ", strip=True) or None
            container = quote.select_one(".PostContentContainer[data-exec]")
            if container is not None:
                try:
                    init = json.loads(container["data-exec"])["PostContentContainer/init"]
                    item = init["item"]
                except (ValueError, TypeError, KeyError):
                    item = None
                if isinstance(item, dict):
                    owner = _integer(item.get("owner_id"))
                    post_id = _integer(item.get("id"))
                    if owner and post_id and post_id > 0 and (
                        not linked_key or (owner, post_id) == (int(linked_key[1]), int(linked_key[2]))
                    ):
                        author = _author_names(init).get(_integer(item.get("from_id")) or 0)
                        original.update(item)
                        original["text"] = _legacy_text(item.get("text"))
                        original["author"] = author or (header.get_text(" ", strip=True) if linked_key else None)
        found[(int(key[1]), int(key[2]))] = original
    return found


def _original_attachments(value: Any) -> list[dict[str, Any]]:
    """Keep public attachment references, not opaque VK access tokens."""
    attachments = []
    if not isinstance(value, list):
        return attachments
    for entry in value:
        if not isinstance(entry, dict):
            continue
        kind = entry.get("type")
        if not isinstance(kind, str) or not re.fullmatch(r"[a-z_]+", kind):
            continue
        payload = entry.get(kind)
        if not isinstance(payload, dict):
            continue
        owner, item_id = _integer(payload.get("owner_id")), _integer(payload.get("id"))
        url = None
        if owner and item_id and item_id > 0 and kind in {"photo", "video", "doc"}:
            url = f"{VK_URL}/{kind}{owner}_{item_id}"
        if kind == "link" and isinstance(payload.get("url"), str):
            try:
                parsed = urlsplit(payload["url"])
                if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username:
                    url = payload["url"]
            except ValueError:
                pass
        attachments.append({"type": kind, "owner_id": owner, "id": item_id, "url": url})
    return attachments


def _deleted(item: dict[str, Any]) -> bool:
    return any(item.get(key) is True or _integer(item.get(key)) == 1
               for key in ("is_deleted", "deleted"))


def _repost_fields(
    item: dict[str, Any], authors: dict[int, str], legacy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    history = item.get("copy_history")
    has_history = isinstance(history, list) and bool(history)
    if not (has_history or legacy is not None or item.get("is_repost") is True):
        return {"is_repost": False, "original": None}
    first = history[0] if has_history else None
    original = first if isinstance(first, dict) and first else (legacy or {})
    owner, post_id = _integer(original.get("owner_id")), _integer(original.get("id"))
    author_id = _integer(original.get("from_id"))
    date = _date(original.get("date"))
    text = original.get("text")
    text = text if isinstance(text, str) else None
    attachments = _original_attachments(original.get("attachments"))
    if _deleted(original) or original.get("is_unavailable") is True or original.get("can_access") is False:
        text, attachments = None, []
    available = bool((text or "").strip() or attachments)
    return {
        "is_repost": True,
        "original": {
            "status": "available" if available else "unavailable",
            "id": post_id,
            "owner_id": owner,
            "author_id": author_id,
            "url": f"{VK_URL}/wall{owner}_{post_id}" if owner and post_id and post_id > 0 else None,
            "author": authors.get(author_id or 0) or original.get("author"),
            "date": date.isoformat().replace("+00:00", "Z") if date else None,
            "text": text,
            "attachments": attachments,
        },
    }


def _original_lines(original: dict[str, Any] | None, markdown: bool) -> list[str]:
    if original is None:
        return []
    title = "Original post"
    lines = ["", f"**{title}**" if markdown else title]
    lines.extend(value for value in (original["url"], original["author"], original["date"]) if value)
    if original["status"] == "unavailable":
        return [*lines, "Original post is unavailable."]
    if original["text"]:
        lines.extend(["", original["text"]])
    for item in original["attachments"]:
        if item["url"]:
            lines.append(f'{item["type"]}: {item["url"]}')
    return lines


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
                text = _legacy_text(item.get("text", ""))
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
        _raise_for_wall_status(page)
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

    cache_version = 2
    request_only_options = frozenset({"continuation"})

    @property
    def metadata(self) -> FetcherMetadata:
        return FetcherMetadata(
            name="vk-wall",
            description="Fetch posts from one public VK wall page",
            is_special=True,
            supported_formats=["markdown", "text", "json"],
            config_options={
                "continuation": ConfigOption(
                    default=None, description="Continuation object from the preceding JSON response"
                ),
                "skip_pinned": ConfigOption(
                    default=False, description="Skip entries marked as pinned by VK"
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
            raise ValidationError("VK wall options must use skip_pinned or continuation")
        skip_pinned = options.get("skip_pinned", metadata.config_options["skip_pinned"].default)
        if type(skip_pinned) is not bool:
            raise ValidationError("skip_pinned must be a boolean")

        path, expected_owner = target
        continuing = "continuation" in options
        legacy_reposts = {}
        if continuing:
            owner, response, context = _next_wall_page(options["continuation"], path, expected_owner)
        else:
            try:
                page = requests.get(f"{VK_URL}/{path}", headers=HEADERS, timeout=45, allow_redirects=False)
                _raise_for_wall_status(page)
                if page.status_code != 200:
                    raise FetchError("Unexpected HTTP status for public VK wall")
            except requests.RequestException:
                raise FetchError("Failed to fetch VK wall") from None
            owner, response = _wall_response(page.text, expected_owner)
            legacy_reposts = _legacy_reposts(page.text)
            context = _wall_context(page.text) if output_format == "json" else {}
        canonical_url = f"{VK_URL}/wall{owner}"
        authors = _author_names(response)
        seen: set[int] = set()
        emitted: set[int] = set()
        posts = []
        unreadable = False
        for item in response["items"]:
            if not isinstance(item, dict) or _integer(item.get("owner_id")) != owner:
                unreadable = True
                continue
            post_id = _integer(item.get("id"))
            text = item.get("text", "")
            if post_id is None or post_id <= 0:
                unreadable = True
                continue
            repost = _repost_fields(item, authors, legacy_reposts.get((owner, post_id)))
            if not isinstance(text, str):
                if not repost["is_repost"]:
                    unreadable = True
                    continue
                text = ""
            seen.add(post_id)
            is_pinned = item.get("is_pinned") is True or _integer(item.get("is_pinned")) == 1
            if post_id in emitted or (skip_pinned and is_pinned):
                continue
            emitted.add(post_id)
            date = _date(item.get("date"))
            posts.append(
                {
                    "id": post_id,
                    "url": f"{canonical_url}_{post_id}",
                    "text": text,
                    "date": date.isoformat().replace("+00:00", "Z") if date else None,
                    "author": authors.get(_integer(item.get("from_id")) or 0),
                    "is_pinned": is_pinned,
                    **repost,
                }
            )
        if unreadable and not seen:
            raise FetchError("VK did not return readable posts for this wall")
        complete = (
            not continuing
            and not unreadable
            and _integer(response.get("count")) == len(seen)
        )
        data = {"url": canonical_url, "posts": posts, "complete": complete}
        if output_format == "json":
            next_cursor = _page_cursor(response.get("next_from"))
            if (
                not unreadable and next_cursor and context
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
                data["pagination_status"] = "end" if end and not unreadable else "unavailable"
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
            lines.extend(_original_lines(post["original"], markdown))
        return "\n".join(lines)


def cli() -> None:
    """Entry point for the VK wall console script."""
    VKWallFetcher.run_cli(url_help="Public VK wall URL")


if __name__ == "__main__":
    cli()
