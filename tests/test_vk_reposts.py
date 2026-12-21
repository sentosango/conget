import html
import json
import unittest
from unittest.mock import patch

from src.fetchers.vk_post import VKPostFetcher
from src.fetchers.vk_wall import VKWallFetcher
from test_vk_post import page as post_page
from test_vk_wall import page as wall_page, response

WALL = "https://vk.ru/wall-123"
POST = WALL + "_45"
ORIGINAL = {
    "id": 27, "owner_id": -456, "from_id": -456, "date": 1700000000,
    "text": "Original content",
    "attachments": [
        {"type": "photo", "photo": {"owner_id": -456, "id": 31, "access_key": "not-exported"}},
        {"type": "link", "link": {"url": "https://example.com/article"}},
    ],
}
GROUPS = [{"id": 123, "name": "Wall owner"}, {"id": 456, "name": "Original author"}]


def legacy_container(item, groups=()):
    payload = html.escape(json.dumps({"PostContentContainer/init": {
        "item": item, "groups": list(groups),
    }}), quote=True)
    return f'<div class="PostContentContainer" data-exec="{payload}"></div>'


def wrapped(post_id, own_text, original=None):
    item = {"id": post_id, "owner_id": -123, "text": own_text, "copy_history": None}
    body = legacy_container(item)
    if original is not None:
        key = f'{original["owner_id"]}_{original["id"]}'
        body += (
            f'<div class="copy_quote"><a class="CopyPost__authorLink" data-post-id="{key}" '
            f'data-parent-post-id="-123_{post_id}">Original author</a>'
            + legacy_container(original, GROUPS)
            + '</div>'
        )
    return f'<div data-testid="post" class="post_copy" data-post-id="-123_{post_id}">{body}</div>'


class VKRepostTests(unittest.TestCase):
    @patch("requests.get")
    def test_both_fetchers_keep_repost_and_original_separate(self, get):
        for variant, own_text, history in (
            ("ordinary", "Own post", []),
            ("without comment", "", [ORIGINAL]),
            ("with comment", "Own comment", [ORIGINAL]),
            ("unavailable", "", [{"id": 27, "owner_id": -456, "is_deleted": 1,
                                  "text": "must not be returned"}]),
            ("unknown original", "", [None]),
        ):
            item = {"id": 45, "owner_id": -123, "from_id": -123,
                    "text": own_text, "copy_history": history}
            for fetcher, url, source in (
                (VKPostFetcher(), POST, post_page([item], groups=GROUPS)),
                (VKWallFetcher(), WALL, wall_page([item], count=1, groups=GROUPS)),
            ):
                with self.subTest(variant=variant, fetcher=type(fetcher).__name__):
                    get.return_value = response(source)
                    data = json.loads(fetcher.fetch(url, "json").content)
                    data = data["posts"][0] if "posts" in data else data
                    self.assertEqual(data["text"], own_text)
                    self.assertEqual(data["url"], POST)
                    self.assertEqual(data["is_repost"], bool(history))
                    if not history:
                        self.assertIsNone(data["original"])
                        continue
                    original = data["original"]
                    if history == [ORIGINAL]:
                        self.assertEqual(original["status"], "available")
                        self.assertEqual(original["text"], "Original content")
                        self.assertEqual(original["url"], "https://vk.ru/wall-456_27")
                        self.assertEqual(original["author"], "Original author")
                        self.assertEqual(original["date"], "2023-11-14T22:13:20Z")
                        self.assertEqual(original["attachments"][0]["url"], "https://vk.ru/photo-456_31")
                        self.assertNotIn("access_key", json.dumps(original))
                    else:
                        self.assertEqual(original["status"], "unavailable")
                        self.assertIsNone(original["text"])
                    for fmt in ("markdown", "text"):
                        content = fetcher.fetch(url, fmt).content
                        self.assertIn("Original post", content)
                        if own_text:
                            self.assertLess(content.index(own_text), content.index("Original post"))
                        self.assertIn("Original content" if history == [ORIGINAL] else
                                      "Original post is unavailable.", content)

    @patch("requests.get")
    def test_legacy_quote_is_matched_to_its_own_post(self, get):
        original = {**ORIGINAL, "text": "First<br>Second"}
        get.return_value = response(wrapped(46, "", {**original, "id": 30})
                                    + wrapped(45, "Own comment", original))
        data = VKPostFetcher().fetch(POST, "json").metadata
        self.assertEqual(data["text"], "Own comment")
        self.assertEqual(data["original"]["id"], 27)
        self.assertEqual(data["original"]["text"], "First\nSecond")
        self.assertEqual(data["original"]["author"], "Original author")
        posts = VKWallFetcher().fetch(WALL, "json").metadata["posts"]
        self.assertEqual([p["original"]["id"] for p in posts], [30, 27])

    @patch("requests.get")
    def test_legacy_missing_original_is_still_a_repost(self, get):
        get.return_value = response(wrapped(45, ""))
        data = VKPostFetcher().fetch(POST, "json").metadata
        self.assertTrue(data["is_repost"])
        self.assertEqual(data["original"]["status"], "unavailable")
