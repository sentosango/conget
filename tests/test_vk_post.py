"""Offline contract tests for fetching an individual public VK post."""

import html
import json
import unittest
from unittest.mock import Mock, patch

import requests

from src.cli.fetch import select_best_fetcher
from src.conget import Conget
from src.core.exceptions import FetchError, ValidationError
from src.fetchers.vk_post import VKPostFetcher
from src.fetchers.vk_wall import VKWallFetcher


CANONICAL = "https://vk.ru/wall-123_45"


def page(items, profiles=None, groups=None):
    payload = {
        "method": "wall.getById",
        "request": {"posts": "-123_45", "extended": "1"},
        "response": {
            "items": items,
            "profiles": profiles or [],
            "groups": groups or [],
        },
    }
    return "<html><script>window.data = " + json.dumps(payload) + ";</script></html>"


def legacy(owner, post_id, item):
    payload = html.escape(
        json.dumps({"PostContentContainer/init": {"item": item}}), quote=True
    )
    return (
        f'<div data-testid="post" data-post-id="{owner}_{post_id}">'
        f'<div class="PostContentContainer" data-exec="{payload}"></div></div>'
    )


def response(body):
    result = Mock()
    result.text = body
    result.raise_for_status.return_value = None
    return result


class VKPostTests(unittest.TestCase):
    def setUp(self):
        self.fetcher = VKPostFetcher()
        self.wall = VKWallFetcher()

    def test_post_takes_priority_over_wall(self):
        client = Conget()
        for url in (
            "https://m.vk.ru/club123?w=wall-123_45",
            "https://m.vk.com/wall-123_45",
            "https://vk.ru/?w=wall-123_45",
            "https://vk.com/feed?w=wall123_45",
            "https://vk.ru/wall-123_45",
            "https://vk.com/community?w=wall-123_45",
            "https://vk.ru/id123?w=wall-123_45",
            "https://vk.ru/wall-123?%77=wall-123_45",
        ):
            with self.subTest(url=url):
                self.assertTrue(self.wall.can_fetch(url))
                self.assertTrue(self.fetcher.can_fetch(url))
                self.assertEqual(client.select_fetcher(url), "vk-post")
                self.assertEqual(select_best_fetcher(client.fetchers, url), "vk-post")

    def test_routing_and_normalization(self):
        urls = (
            "https://m.vk.ru/wall-123_45?reply=8&thread=2",
            "https://m.vk.com/club123?w=wall-123_45",
            "https://www.vk.com/wall-123_45/",
            "https://www.vk.ru/event123?w=wall-123_45",
            "https://vk.com/wall-123_45",
            "https://vk.ru/wall-123_45",
            "https://vk.ru/wall-123_45/all",
            "https://vk.com/wall-123?w=wall-123_45",
            "https://vk.com/community?w=wall-123_45",
            "https://vk.ru/?w=wall-123_45",
            "https://vk.com/feed?w=wall%2D123%5F45",
            "https://vk.ru/id123?w=wall-123_45%2Fall",
        )
        with patch(
            "requests.get",
            return_value=response(
                page([{"id": 45, "owner_id": -123, "text": "Target"}])
            ),
        ) as get:
            for url in urls:
                with self.subTest(url=url):
                    self.assertTrue(self.fetcher.can_fetch(url))
                    result = self.fetcher.fetch(url, "json")
                    self.assertEqual(result.url, CANONICAL)
                    self.assertEqual(get.call_args.args[0], CANONICAL)
            self.assertEqual(get.call_count, len(urls))

    def test_wall_and_invalid_links_are_not_posts(self):
        for url in (
            "https://vk.com/wall-123",
            "https://vk.ru/club123",
            "https://vk.ru/id123",
        ):
            with self.subTest(url=url):
                self.assertFalse(self.fetcher.can_fetch(url))
                self.assertTrue(self.wall.can_fetch(url))
        for url in (
            "http://vk.com/wall-123_45",
            "https://vk.com.evil.test/wall-123_45",
            "https://m.vk.com.evil.test/wall-123_45",
            "https://m.vk.ru/video-123_45",
            "https://vk.com/video-123_45",
            "https://vk.com/feed?z=wall-123_45",
            "https://vk.com/feed?w=wall-123_45&z=video-123_45",
            "https://vk.com/feed?w=wall-123_45&w=wall-123_46",
            "https://vk.com/wall-123_45?w=wall-123_46",
            "https://vk.com/wall123_45?w=wall123_46",
            "https://vk.com/wall0_45",
            "https://vk.com/wall-123_0",
            "https://vk.com/wall-123_45/video",
            "https://vk.com/feed?w=video-123_45",
        ):
            with self.subTest(url=url):
                self.assertFalse(self.fetcher.can_fetch(url))
                with self.assertRaises(ValidationError):
                    self.fetcher.fetch(url, "json")

    @patch("requests.get")
    def test_exact_owner_and_id_and_metadata(self, get):
        get.return_value = response(
            page(
                [
                    {"id": 45, "owner_id": 123, "text": "Wrong sign"},
                    {"id": 46, "owner_id": -123, "text": "Wrong post"},
                    {
                        "id": 45,
                        "owner_id": -123,
                        "from_id": -123,
                        "date": 1700000000,
                        "text": "Selected",
                    },
                ],
                groups=[{"id": 123, "name": "Community"}],
            )
        )
        result = self.fetcher.fetch("https://vk.com/wall-123_45", "json")
        data = json.loads(result.content)
        expected = {
            "id": 45,
            "owner_id": -123,
            "url": CANONICAL,
            "text": "Selected",
            "author": "Community",
            "date": "2023-11-14T22:13:20Z",
        }
        for key, value in expected.items():
            self.assertEqual(data[key], value)
            self.assertEqual(result.metadata[key], value)
        get.assert_called_once()
        self.assertIn("headers", get.call_args.kwargs)
        self.assertIn("timeout", get.call_args.kwargs)

    @patch("requests.get")
    def test_positive_owner_and_profile_author(self, get):
        get.return_value = response(
            page(
                [{"id": 45, "owner_id": 123, "from_id": 123, "text": "Personal"}],
                profiles=[{"id": 123, "first_name": "Jane", "last_name": "Doe"}],
            )
        )
        for url in (
            "https://vk.com/wall123_45",
            "https://vk.ru/wall123?w=wall123_45",
        ):
            with self.subTest(url=url):
                self.assertTrue(self.fetcher.can_fetch(url))
                self.assertTrue(self.wall.can_fetch(url))
                result = self.fetcher.fetch(url, "json")
                data = json.loads(result.content)
                self.assertEqual(data["owner_id"], 123)
                self.assertEqual(data["author"], "Jane Doe")
                self.assertIsNone(data["date"])
                self.assertEqual(get.call_args.args[0], "https://vk.ru/wall123_45")

    @patch("requests.get")
    def test_legacy_selection_and_html_text(self, get):
        get.return_value = response(
            legacy(123, 45, {"text": "Wrong"})
            + legacy(
                -123, 45, {"text": "First<br>Second &amp; third", "date": 1700000000}
            )
        )
        data = json.loads(self.fetcher.fetch(CANONICAL, "json").content)
        self.assertEqual(data["text"], "First\nSecond & third")
        self.assertEqual(data["owner_id"], -123)
        self.assertEqual(data["id"], 45)
        self.assertIsNone(data["author"])

    @patch("requests.get")
    def test_legacy_author_matches_post_wrapper(self, get):
        def with_author(owner, post_id, author, text):
            post = legacy(owner, post_id, {"text": text})
            header = (
                f'<a class="PostHeaderTitle__authorLink" data-post-id="{owner}_{post_id}">'
                f'<span class="PostHeaderTitle__authorName">{author}</span></a>'
            )
            return post.replace(
                '<div class="PostContentContainer"',
                header + '<div class="PostContentContainer"',
            )

        get.return_value = response(
            with_author(-123, 46, "Other author", "Other post")
            + with_author(-123, 45, "Target author", "Target post")
        )
        result = self.fetcher.fetch(CANONICAL, "json")
        self.assertEqual(json.loads(result.content)["author"], "Target author")
        self.assertEqual(result.metadata["author"], "Target author")

    @patch("requests.get")
    def test_text_and_markdown(self, get):
        get.return_value = response(
            page(
                [
                    {
                        "id": 45,
                        "owner_id": -123,
                        "from_id": -123,
                        "date": 1700000000,
                        "text": "Post text",
                    }
                ],
                groups=[{"id": 123, "name": "Community"}],
            )
        )
        for fmt in ("text", "markdown"):
            with self.subTest(format=fmt):
                result = self.fetcher.fetch(CANONICAL, fmt)
                for value in (CANONICAL, "Post text", "Community", "2023-11-14"):
                    self.assertIn(value, result.content)

    @patch("requests.get")
    def test_inaccessible_missing_and_blank(self, get):
        for body in (
            "<html>Sign in</html>",
            '<script>{"method":"wall.getById","response":{"error_code":15}}</script>',
            page([]),
            page([{"id": 45, "owner_id": 123, "text": "Wrong owner"}]),
            page([{"id": 46, "owner_id": -123, "text": "Wrong id"}]),
            page([{"id": 45, "owner_id": -123, "text": "  \n "}]),
            legacy(-123, 45, {"text": ""}),
        ):
            with self.subTest(body=body):
                get.return_value = response(body)
                with self.assertRaises(FetchError):
                    self.fetcher.fetch(CANONICAL, "json")

    @patch("requests.get")
    def test_deleted_post_with_placeholder_text(self, get):
        for field in ("is_deleted", "deleted"):
            for flag in (True, 1, "1"):
                with self.subTest(field=field, flag=flag):
                    get.return_value = response(
                        page(
                            [
                                {
                                    "id": 45,
                                    "owner_id": -123,
                                    "text": "Deleted",
                                    field: flag,
                                }
                            ]
                        )
                    )
                    with self.assertRaises(FetchError):
                        self.fetcher.fetch(CANONICAL, "json")

    @patch("requests.get")
    def test_zero_deletion_flags_with_valid_text(self, get):
        get.return_value = response(
            page(
                [
                    {
                        "id": 45,
                        "owner_id": -123,
                        "text": "Available",
                        "is_deleted": 0,
                        "deleted": "0",
                    }
                ]
            )
        )
        result = self.fetcher.fetch(CANONICAL, "json")
        self.assertEqual(result.metadata["text"], "Available")

    @patch("requests.get")
    def test_network_and_http_failure(self, get):
        get.side_effect = requests.RequestException("offline")
        with self.assertRaises(FetchError):
            self.fetcher.fetch(CANONICAL, "json")
        get.side_effect = None
        get.return_value = response("")
        get.return_value.raise_for_status.side_effect = requests.HTTPError("403")
        with self.assertRaises(FetchError):
            self.fetcher.fetch(CANONICAL, "json")


if __name__ == "__main__":
    unittest.main()
