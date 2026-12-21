import json
import unittest
from unittest.mock import patch

import requests

from src.core.exceptions import FetchError, HTTPError, RateLimitError, ValidationError
from src.fetchers.telegram_feed import TelegramFeedFetcher
from src.fetchers.telegram_post import TelegramPostFetcher


URL = "https://t.me/example"
FIRST_PAGE = "https://t.me/s/example"
OLDER = FIRST_PAGE + "?before=10"


def post(post_id, body="", channel="example", date="2026-12-18T10:00:00+03:00"):
    return f"""
      <div class="tgme_widget_message" data-post="{channel}/{post_id}">
        {body}
        <a class="tgme_widget_message_date" href="https://t.me/{channel}/{post_id}">
          <time datetime="{date}">10:00</time>
        </a>
      </div>"""


def page(*posts, older=None):
    more = (f'<a class="tme_messages_more js-messages_more" data-before="10" href="{older}">'
            'Loading</a>' if older else "")
    return '<section class="tgme_channel_history">' + more + "".join(posts) + "</section>"


def response(html="", status=200, headers=None):
    r = requests.Response()
    r.status_code = status
    r._content = html.encode()
    r.encoding = "utf-8"
    r.headers.update(headers or {})
    return r


class TelegramFeedTest(unittest.TestCase):
    def setUp(self):
        self.fetcher = TelegramFeedFetcher()

    def test_fetcher_name(self):
        self.assertEqual(self.fetcher.metadata.name, "telegram-feed")

    def test_channel_and_post_routes_do_not_overlap(self):
        for url in (URL, URL + "/", "https://t.me/s/Example"):
            self.assertTrue(self.fetcher.can_fetch(url))
            self.assertFalse(TelegramPostFetcher().can_fetch(url))
        self.assertFalse(self.fetcher.can_fetch(URL + "/10"))
        self.assertTrue(TelegramPostFetcher().can_fetch(URL + "/10"))
        self.assertFalse(self.fetcher.can_fetch("https://t.me/share"))
        self.assertFalse(self.fetcher.can_fetch("https://not-telegram.test/example"))

    @patch("src.fetchers.telegram_feed.requests.get")
    def test_posts_and_continuation(self, get):
        get.side_effect = [
            response(page(
                post(10, '<div class="tgme_widget_message_text">Привет</div>'),
                post(11, '<div class="tgme_widget_message_unsupported">Open Telegram</div>'),
                post(12),
                older="/s/example?before=10",
            )),
            response(page(post(9))),
        ]
        result = self.fetcher.fetch(URL, "json")
        self.assertEqual(result.fetcher_name, "telegram-feed")
        first = json.loads(result.content)
        self.assertEqual(first["continuation"], OLDER)
        self.assertEqual([p["id"] for p in first["posts"]], [10, 11, 12])
        self.assertEqual(first["posts"][0]["date"], "2026-12-18T07:00:00Z")
        self.assertEqual(first["posts"][0]["url"], URL + "/10")
        self.assertEqual(first["posts"][0]["text"], "Привет")
        self.assertIsNone(first["posts"][1]["text"])
        self.assertEqual([p["content_status"] for p in first["posts"]],
                         ["available", "unavailable", "no_text"])
        older = json.loads(self.fetcher.fetch(
            URL, "json", {"continuation": first["continuation"]}).content)
        self.assertEqual([p["id"] for p in older["posts"]], [9])
        self.assertIsNone(older["continuation"])
        self.assertEqual([call.args[0] for call in get.call_args_list], [FIRST_PAGE, OLDER])
        self.assertTrue(all(not call.kwargs["allow_redirects"] for call in get.call_args_list))

    @patch("src.fetchers.telegram_feed.requests.get")
    def test_invalid_continuation_is_rejected_before_any_request(self, get):
        for bad in (None, "/s/example?before=9", "https://evil.test/s/example?before=9",
                    "https://t.me/s/other?before=9", OLDER + "&after=1"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                self.fetcher.fetch(URL, "json", {"continuation": bad})
        get.assert_not_called()

    @patch("src.fetchers.telegram_feed.requests.get")
    def test_bad_page_cannot_be_mistaken_for_empty_channel(self, get):
        for bad in ("<html>login</html>", page(), page(post(2, date="tomorrow")),
                    page(post(2, channel="foreign")), page(post(2), older="https://evil.test/")):
            get.return_value = response(bad)
            with self.subTest(bad=bad), self.assertRaises(FetchError):
                self.fetcher.fetch(URL, "json")

    @patch("src.fetchers.telegram_feed.requests.get")
    def test_pagination_loop_is_not_returned(self, get):
        get.return_value = response(page(post(9), older=OLDER))
        with self.assertRaises(FetchError):
            self.fetcher.fetch(URL, "json", {"continuation": OLDER})

    @patch("src.fetchers.telegram_feed.requests.get")
    def test_rate_limit_and_other_http_errors(self, get):
        get.return_value = response(status=429, headers={"Retry-After": "17"})
        with self.assertRaises(RateLimitError) as err:
            self.fetcher.fetch(URL, "json")
        self.assertEqual(err.exception.retry_after_seconds, 17)
        get.return_value = response(status=403)
        with self.assertRaises(HTTPError) as err:
            self.fetcher.fetch(URL, "text")
        self.assertEqual(err.exception.status_code, 403)

    @patch("src.fetchers.telegram_feed.requests.get")
    def test_human_formats_keep_unavailable_post_and_older_link(self, get):
        get.return_value = response(page(post(
            11, '<div class="tgme_widget_message_unsupported">Open Telegram</div>'
        ), older=OLDER))
        for fmt in ("markdown", "text"):
            result = self.fetcher.fetch(URL, fmt)
            self.assertIn(URL + "/11", result.content)
            self.assertIn("Not available in the web preview.", result.content)
            self.assertIn(OLDER, result.content)
