"""Shared extraction and rendering for Telegram messages."""

import re

from bs4 import Tag

from src.core.formatters import html_to_markdown, markdown_to_text

TELEGRAM = "https://t.me"
FORWARDED_POST_URL = re.compile(
    r"https://t\.me/(?:[a-zA-Z0-9_]+|c/[1-9][0-9]*)/[1-9][0-9]*"
)

ForwardedSource = dict[str, str | None]


def extract_forwarded_from(message: Tag) -> ForwardedSource | None:
    marker = message.select_one(".tgme_widget_message_forwarded_from")
    if marker is None:
        return None

    source = marker.select_one(".tgme_widget_message_forwarded_from_name")
    name = source.get_text(" ", strip=True) if source is not None else ""
    href = source.get("href") if source is not None and source.name == "a" else None
    url = None
    if isinstance(href, str):
        candidate = TELEGRAM + href if href.startswith("/") else href
        if FORWARDED_POST_URL.fullmatch(candidate):
            url = candidate
    return {"name": name or None, "url": url}


def extract_message_text(message: Tag, *, include_links: bool = True) -> str:
    node = message.select_one(".tgme_widget_message_text")
    if node is None:
        return ""

    # In feeds Telegram links hashtags to its local search; embeds show plain tags.
    for link in node.select('a[href^="?q="]'):
        if link.get_text(strip=True).startswith("#"):
            link.unwrap()

    text = html_to_markdown(node.decode_contents(), strip_links=not include_links)
    # Telegram uses one <br> for a line break and repeated <br>s for paragraphs.
    return re.sub(r" {2}\n(?: {2}\n)+", lambda m: "\n" * m[0].count("\n"), text).strip()


def format_message(
    *, channel: str, url: str, date: str | None, source: ForwardedSource | None,
    text: str, plain: bool, include_links: bool = True,
) -> str:
    fields = [f"**Channel:** {channel}", f"**URL:** {url}"]
    if date:
        fields.append(f"**Date:** {date.split('T', 1)[0]}")
    if source is not None:
        name = " ".join((source["name"] or "Unknown").split())
        if not plain:
            name = re.sub(r"([\\`*_{}\[\]<>])", r"\\\1", name)
        field = f"**Forwarded from:** {name}"
        if include_links and (original := source["url"]):
            field += f" ({original})" if plain else f" (<{original}>)"
        fields.append(field)

    if plain:
        return "\n\n".join((
            "\n".join(field.replace("**", "", 2) for field in fields),
            "Post",
            markdown_to_text(text),
        ))
    return "\n\n".join(("  \n".join(fields), "## Post", text))
