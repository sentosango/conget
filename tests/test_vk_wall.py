"""Offline contract tests for the public VK wall fetcher."""

import html
import json
import unittest
from unittest.mock import Mock, patch

import requests

from src.conget import Conget
from src.core.exceptions import CongetError
from src.fetchers.vk_wall import VKWallFetcher


URL = "https://vk.com/wall-123"
CANONICAL = "https://vk.ru/wall-123"
POSTS = [
    {"id": 3, "owner_id": -123, "date": 1700000002, "text": "Pinned", "is_pinned": 1},
    {"id": 2, "owner_id": -123, "date": 1700000001, "text": ""},
    {"id": 3, "owner_id": -123, "date": 1700000002, "text": "Pinned", "is_pinned": 1},
    {"id": 1, "owner_id": -123, "date": 1700000000, "text": "Old"},
    {"id": 4, "owner_id": -123, "text": "No date"},
]


def page(items=POSTS, count=100, domain=-123):
    data = {
        "method": "wall.get",
        "request": {"domain": domain},
        "response": {
            "count": count,
            "items": items,
            "groups": [{"id": 123, "name": "Example"}],
        },
    }
    return (
        "<html><script>window.data = "
        + json.dumps(data, ensure_ascii=False)
        + ";</script></html>"
    )


def response(body):
    result = Mock()
    result.text = body
    result.status_code = 200
    result.raise_for_status.return_value = None
    return result


class VKWallTests(unittest.TestCase):
    def setUp(self):
        self.fetcher = VKWallFetcher()

    def test_routing(self):
        for url in (
            URL,
            "https://vk.ru/wall-123",
            "https://vk.com/club123",
            "https://vk.ru/public123",
            "https://vk.com/kodimua",
            "https://vk.com/id123",
            "https://vk.com/wall-123_456",
            "https://vk.com/id123?w=wall123_1",
            "https://vk.ru/kodimua?%77=wall-123_456",
            "https://vk.com/wall-123?w=wall-123_456",
        ):
            with self.subTest(url=url):
                self.assertTrue(self.fetcher.can_fetch(url))
        for url in (
            "https://vk.ru/club123?w=video-123_1",
            "https://vk.ru/club123?w=wall-123_1&w=wall-123_2",
            "https://vk.ru/wall-123_1?w=wall-123_2",
            "https://vk.com/id0",
            "https://vk.com/video-123_456",
            "https://vk.ru/videos123",
            "https://vk.ru/video_playlist123_456",
            "https://vk.com/kodimua?z=video-123_456",
            "https://vk.ru/feed",
            "https://vk.ru/",
            "https://vk.ru/feed?w=wall-123_456&w=wall123_789",
            "https://vk.ru/?w=wall-123_456&z=video-123_1",
            "https://vk.com/wall-123/video",
            "http://vk.com/club123",
            "https://vk.com.evil.test/club123",
            "https://m.vk.ru.evil.test/club123",
            "https://m.vk.com/video-123_45",
        ):
            with self.subTest(url=url):
                self.assertFalse(self.fetcher.can_fetch(url))

    @patch("src.fetchers.vk_wall.requests.get")
    def test_wall_request_ignores_post_selector(self, get):
        for path, expected, owner in (
            ("wall-123_45", "wall-123", -123),
            ("?w=wall-123_45", "wall-123", -123),
            ("feed?w=wall123_45%2Fall", "wall123", 123),
            ("community?w=wall-123_45", "community", -123),
            ("wall-123?w=wall-123_45", "wall-123", -123),
            ("id123?w=wall-456_45", "wall123", 123),
        ):
            with self.subTest(path=path):
                get.return_value = response(page(items=[], count=0, domain=owner))
                result = self.fetcher.fetch(f"https://vk.com/{path}", "json")
                self.assertEqual(get.call_args.args[0], f"https://vk.ru/{expected}")
                self.assertEqual(result.url, f"https://vk.ru/wall{owner}")

    @patch("src.fetchers.vk_wall.requests.get")
    def test_normalization_one_request_and_json(self, get):
        get.return_value = response(page(domain="-123"))
        result = self.fetcher.fetch(URL, "json")
        get.assert_called_once()
        self.assertEqual(get.call_args.args[0], CANONICAL)
        self.assertIn("headers", get.call_args.kwargs)
        self.assertIn("timeout", get.call_args.kwargs)
        data = json.loads(result.content)
        self.assertEqual(data["url"], CANONICAL)
        self.assertEqual(result.metadata["url"], CANONICAL)
        self.assertEqual(data["posts"], result.metadata["posts"])
        self.assertFalse(data["complete"])
        self.assertFalse(result.metadata["complete"])
        posts = data["posts"]
        self.assertEqual([p["id"] for p in posts], [3, 2, 1, 4])
        self.assertEqual(posts[0]["url"], "https://vk.ru/wall-123_3")
        self.assertTrue(posts[0]["is_pinned"])
        self.assertEqual(posts[1]["text"], "")
        self.assertIsNone(posts[-1]["date"])
        self.assertEqual(
            posts[0]["date"].replace("Z", "+00:00"), "2023-11-14T22:13:22+00:00"
        )
        self.assertIn("author", posts[0])

    @patch("src.fetchers.vk_wall.requests.get")
    def test_limit_and_since(self, get):
        get.return_value = response(page())
        for since in (1700000000, "2023-11-14T22:13:20Z"):
            with self.subTest(since=since):
                result = self.fetcher.fetch(URL, "json", {"since": since, "limit": 1})
                data = json.loads(result.content)
                self.assertEqual([p["id"] for p in data["posts"]], [3])
                self.assertFalse(data["complete"])
        result = self.fetcher.fetch(URL, "json", {"since": 1700000000})
        self.assertEqual([p["id"] for p in json.loads(result.content)["posts"]], [3, 2])

    @patch("src.fetchers.vk_wall.requests.get")
    def test_invalid_options(self, get):
        for options in (
            {"limit": 0},
            {"limit": -1},
            {"limit": True},
            {"limit": 1.5},
            {"since": "not-a-date"},
        ):
            with self.subTest(options=options), self.assertRaises(CongetError):
                self.fetcher.fetch(URL, "json", options)
        get.assert_not_called()

    @patch("src.fetchers.vk_wall.requests.get")
    def test_page_limit_defaults_to_twenty(self, get):
        items = [
            {"id": i, "owner_id": -123, "date": 1700000000, "text": str(i)}
            for i in range(1, 26)
        ]
        get.return_value = response(page(items, count=25))
        data = json.loads(self.fetcher.fetch(URL, "json").content)
        self.assertEqual(len(data["posts"]), 20)
        self.assertFalse(data["complete"])
        get.assert_called_once()

    @patch("src.fetchers.vk_wall.requests.get")
    def test_formats_include_incomplete_notice(self, get):
        get.return_value = response(page())
        for fmt in ("markdown", "text"):
            with self.subTest(fmt=fmt):
                result = self.fetcher.fetch(URL, fmt)
                self.assertIn("Pinned", result.content)
                self.assertIn("Old", result.content)
                self.assertFalse(result.metadata["complete"])
                self.assertRegex(result.content.lower(), r"incomplete|неполн|не все")

    @patch("src.fetchers.vk_wall.requests.get")
    def test_library_auto_selection_and_options(self, get):
        get.return_value = response(page())
        client = Conget()
        self.assertEqual(client.select_fetcher(URL), "vk-wall")
        self.assertEqual(
            client.analyze_url(URL)["available_fetchers"][0]["name"], "vk-wall"
        )
        self.assertIn("vk-wall", [f["name"] for f in client.list_fetchers("json")])
        data = json.loads(client.fetch(URL, format="json", fetch_options={"limit": 1}))
        self.assertEqual([p["id"] for p in data["posts"]], [3])

    @patch("src.fetchers.vk_wall.requests.get")
    def test_personal_wall(self, get):
        get.return_value = response(
            page([{"owner_id": 123, "id": 1, "text": "Hello"}], count=1, domain=123)
        )
        result = self.fetcher.fetch("https://vk.com/wall123", "json")
        self.assertEqual(result.metadata["posts"][0]["url"], "https://vk.ru/wall123_1")

    @patch("src.fetchers.vk_wall.requests.get")
    def test_profile_normalizes_to_personal_wall(self, get):
        get.return_value = response(
            page([{"owner_id": 123, "id": 1, "text": "Hello"}], count=1, domain=123)
        )
        for domain in (
            "vk.com",
            "vk.ru",
            "m.vk.com",
            "m.vk.ru",
            "www.vk.com",
            "www.vk.ru",
        ):
            with self.subTest(domain=domain):
                url = f"https://{domain}/id123"
                self.assertEqual(Conget().select_fetcher(url), "vk-wall")
                result = self.fetcher.fetch(url, "json")
                self.assertEqual(get.call_args.args[0], "https://vk.ru/wall123")
                self.assertEqual(result.url, "https://vk.ru/wall123")
        get.return_value = response(page(domain=456))
        with self.assertRaises(CongetError):
            self.fetcher.fetch("https://vk.ru/id123", "json")
        get.return_value = response("<html>Login required</html>")
        with self.assertRaises(CongetError):
            self.fetcher.fetch("https://vk.ru/id123", "json")
        get.return_value = response(page([], count=0, domain=123))
        self.assertEqual(
            self.fetcher.fetch("https://vk.ru/id123", "json").metadata["posts"], []
        )

    @patch("src.fetchers.vk_wall.requests.get")
    def test_event_checks_wall_owner(self, get):
        url = "https://m.vk.com/event123?w=wall-456_1"
        get.return_value = response(page())
        self.assertEqual(self.fetcher.fetch(url, "json").url, CANONICAL)
        self.assertEqual(get.call_args.args[0], "https://vk.ru/event123")
        get.return_value = response(page(domain=-456))
        with self.assertRaises(CongetError):
            self.fetcher.fetch(url, "json")

    @patch("src.fetchers.vk_wall.requests.get")
    def test_legacy_post_content(self, get):
        item = {"text": "First<br>Second &amp; third", "date": 1700000000}
        payload = html.escape(json.dumps({"PostContentContainer/init": {"item": item}}))
        get.return_value = response(
            '<div data-testid="post" data-post-id="-123_42">'
            f'<div class="PostContentContainer" data-exec="{payload}"></div></div>'
        )
        data = self.fetcher.fetch(URL, "json").metadata
        self.assertFalse(data["complete"])
        self.assertEqual(data["posts"][0]["text"], "First\nSecond & third")
        self.assertEqual(data["posts"][0]["url"], CANONICAL + "_42")

    @patch("src.fetchers.vk_wall.requests.get")
    def test_different_wall_is_not_a_match(self, get):
        get.return_value = response(page(domain=-456))
        with self.assertRaises(CongetError):
            self.fetcher.fetch(URL, "json")

    @patch("src.fetchers.vk_wall.requests.get")
    def test_empty_wall(self, get):
        get.return_value = response(page([], count=0))
        data = json.loads(self.fetcher.fetch(URL, "json").content)
        self.assertEqual(data["posts"], [])
        self.assertTrue(data["complete"])

    @patch("src.fetchers.vk_wall.requests.get")
    def test_shell_or_error_is_not_an_empty_wall(self, get):
        for body in (
            "<html><body>Sign in to VK</body></html>",
            '<script>{"method":"wall.get","error":{"error_code":15}}</script>',
        ):
            get.return_value = response(body)
            with self.subTest(body=body), self.assertRaises(CongetError):
                self.fetcher.fetch(URL, "json")

    @patch(
        "src.fetchers.vk_wall.requests.get",
        side_effect=requests.RequestException("offline"),
    )
    def test_network_failure(self, get):
        with self.assertRaises(CongetError):
            self.fetcher.fetch(URL, "json")
        get.assert_called_once()

    @patch("src.fetchers.vk_wall.requests.get")
    def test_unsupported_format_and_invalid_url(self, get):
        with self.assertRaises(CongetError):
            self.fetcher.fetch(URL, "xmltei")
        with self.assertRaises(CongetError):
            self.fetcher.fetch("https://vk.com/id0", "json")
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
