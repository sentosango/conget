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


def page(items=POSTS, count=100, domain=-123, groups=None):
    data = {
        "method": "wall.get",
        "request": {"domain": domain},
        "response": {
            "count": count,
            "items": items,
            "groups": [{"id": 123, "name": "Example"}] if groups is None else groups,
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

    def _guest_page(self, items=POSTS):
        initial = page(items).replace('"count": 100', '"count": 100, "next_from": "10"')
        return initial + '<script>vk = {webToken: ' + json.dumps({
            "access_token": "anonym.fixture-token",
            "is_anonym": True,
            "expired_at": 4102444800,
        }) + '};</script>'

    @patch("src.fetchers.vk_wall.requests.post")
    @patch("src.fetchers.vk_wall.requests.get")
    def test_round_trip_continuation_one_request_per_call(self, get, post):
        get.return_value = response(self._guest_page())
        first = json.loads(self.fetcher.fetch(URL, "json").content)
        self.assertEqual(first["pagination_status"], "more")
        self.assertEqual(first["continuation"]["cursor"], "10")
        self.assertEqual(first["continuation"]["token"], "anonym.fixture-token")
        get.assert_called_once()
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        post.assert_not_called()
        post.return_value = response("")
        post.return_value.json.return_value = {"response": {
            "count": 100,
            "items": [{"id": 7, "owner_id": -123, "text": "Next page", "copy_history": [
                {"id": 1, "owner_id": -456, "text": "Original on next page"},
            ]}],
            "next_from": "opaque:page-3",
        }}
        following = json.loads(self.fetcher.fetch(URL, "json", {
            "continuation": first["continuation"],
        }).content)
        self.assertEqual([x["id"] for x in following["posts"]], [7])
        self.assertEqual(following["posts"][0]["original"]["text"], "Original on next page")
        self.assertEqual(following["continuation"]["cursor"], "opaque:page-3")
        self.assertEqual(following["continuation"]["token"], first["continuation"]["token"])
        get.assert_called_once()
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs["data"]["start_from"], "10")
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    @patch("src.fetchers.vk_wall.requests.get")
    def test_human_formats_do_not_return_guest_context(self, get):
        get.return_value = response(self._guest_page())
        for fmt in ("markdown", "text"):
            result = self.fetcher.fetch(URL, fmt)
            self.assertNotIn("anonym.fixture-token", result.content)
            self.assertNotIn("continuation", result.metadata)

    @patch("src.fetchers.vk_wall.requests.get")
    def test_no_continuation_for_partly_unreadable_page(self, get):
        get.return_value = response(self._guest_page([POSTS[0], {"id": 99}]))
        data = self.fetcher.fetch(URL, "json").metadata
        self.assertIsNone(data["continuation"])
        self.assertEqual(data["pagination_status"], "unavailable")

    @patch("src.fetchers.vk_wall.requests.post")
    @patch("src.fetchers.vk_wall.requests.get")
    def test_continuation_expiry_and_wall_binding(self, get, post):
        get.return_value = response(self._guest_page())
        original = self.fetcher.fetch(URL, "json").metadata["continuation"]
        for bad in ({}, None, "start", {**original, "expires_at": 1},
                    {**original, "owner_id": -432}, {**original, "token": "private-token"}):
            with self.subTest(bad=bad), self.assertRaises(CongetError):
                self.fetcher.fetch(URL, "json", {"continuation": bad})
        get.assert_called_once()
        post.assert_not_called()

    @patch("src.fetchers.vk_wall.requests.post")
    @patch("src.fetchers.vk_wall.requests.get")
    def test_continuation_end_and_repeated_cursor(self, get, post):
        get.return_value = response(self._guest_page())
        state = self.fetcher.fetch(URL, "json").metadata["continuation"]
        item = {"id": 7, "owner_id": -123, "text": "Next page"}
        post.return_value = response("")
        for cursor, status in ((None, "end"), ("10", "unavailable")):
            with self.subTest(cursor=cursor):
                post.return_value.json.return_value = {"response": {
                    "items": [item], "next_from": cursor,
                }}
                data = self.fetcher.fetch(URL, "json", {"continuation": state}).metadata
                self.assertIsNone(data["continuation"])
                self.assertEqual(data["pagination_status"], status)

    @patch("src.core.interfaces.CacheManager")
    @patch("src.fetchers.vk_wall.requests.get")
    def test_json_continuation_is_never_cached(self, get, cache):
        get.return_value = response(self._guest_page())
        self.fetcher.fetch_with_cache(URL, "json", cache_ttl=3600)
        get.assert_called_once()
        cache.assert_not_called()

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
    def test_skip_pinned_keeps_chronological_copy(self, get):
        items = POSTS.copy()
        items[2] = {**items[2], "is_pinned": False}
        get.return_value = response(page(items))
        data = self.fetcher.fetch(URL, "json", {"skip_pinned": True}).metadata
        self.assertEqual([p["id"] for p in data["posts"]], [2, 3, 1, 4])
        self.assertFalse(any(p["is_pinned"] for p in data["posts"]))

    @patch("src.fetchers.vk_wall.requests.get")
    def test_skip_pinned_keeps_page_continuation_even_if_no_posts_remain(self, get):
        get.return_value = response(self._guest_page([POSTS[0]]))
        data = self.fetcher.fetch(URL, "json", {"skip_pinned": True}).metadata
        self.assertEqual(data["posts"], [])
        self.assertEqual(data["pagination_status"], "more")
        self.assertEqual(data["continuation"]["cursor"], "10")

    @patch("src.fetchers.vk_wall.requests.get")
    def test_invalid_options(self, get):
        for options in (
            {"limit": 1},
            {"since": "2026-01-01T00:00:00Z"},
            {"skip_pinned": "true"},
            {"skip_pinned": 1},
        ):
            with self.subTest(options=options), self.assertRaises(CongetError):
                self.fetcher.fetch(URL, "json", options)
        get.assert_not_called()

    @patch("src.fetchers.vk_wall.requests.get")
    def test_returns_entire_page_without_local_limit(self, get):
        items = [
            {"id": i, "owner_id": -123, "date": 1700000000, "text": str(i)}
            for i in range(1, 26)
        ]
        get.return_value = response(page(items, count=25))
        data = json.loads(self.fetcher.fetch(URL, "json").content)
        self.assertEqual(len(data["posts"]), 25)
        self.assertTrue(data["complete"])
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
        data = json.loads(client.fetch(URL, format="json", fetch_options={"skip_pinned": True}))
        self.assertEqual([p["id"] for p in data["posts"]], [2, 1, 4])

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
