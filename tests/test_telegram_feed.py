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
    def test_forwarded_metadata_only_from_explicit_telegram_marker(self, get):
        body = '<div class="tgme_widget_message_text">Текст</div>'

        def forwarded(source):
            return ('<div class="tgme_widget_message_forwarded_from accent_color">'
                    f'Forwarded from&nbsp;{source}</div>')

        name_class = 'class="tgme_widget_message_forwarded_from_name"'
        original = "https://t.me/source_channel/697"
        markup_with_link = forwarded(
            f'<a {name_class} href="{original}"><span dir="auto">Канал</span></a>'
        )
        name_only = forwarded(f'<span {name_class}>Alexey Demochko</span>')
        channel_link = forwarded(f'<a {name_class} href="https://t.me/source_channel">Канал</a>')
        text_only = (
            '<div class="tgme_widget_message_text">Forwarded from Alexey Demochko</div>'
        )
        get.return_value = response(page(
            post(10, markup_with_link + body),
            post(11, name_only + body),
            post(12, channel_link + body),
            post(13, text_only),
            post(14, '<div class="tgme_widget_message_unsupported">Open Telegram</div>'),
            post(15, forwarded("") + body),
        ))

        posts = json.loads(self.fetcher.fetch(URL, "json").content)["posts"]
        self.assertEqual([item["is_forwarded"] for item in posts],
                         [True, True, True, False, False, True])
        self.assertEqual([item["forwarded_from"] for item in posts], [
            {"name": "Канал", "url": original},
            {"name": "Alexey Demochko", "url": None},
            {"name": "Канал", "url": None},
            None,
            None,
            {"name": None, "url": None},
        ])
        self.assertEqual(posts[0]["url"], URL + "/10")
        self.assertEqual(posts[0]["text"], "Текст")
        self.assertEqual(posts[4]["content_status"], "unavailable")

    @patch("src.fetchers.telegram_feed.requests.get")
    def test_human_formats_show_forwarded_source_before_post_body(self, get):
        body = '<div class="tgme_widget_message_text">Example body</div>'
        original = "https://t.me/source_channel/697"
        source = ('<div class="tgme_widget_message_forwarded_from">'
                  f'<a class="tgme_widget_message_forwarded_from_name" href="{original}">'
                  '[Source]</a></div>')
        hidden = '<div class="tgme_widget_message_forwarded_from">Forwarded from</div>'
        get.return_value = response(page(post(10, source + body), post(11, hidden + body),
                                         post(12, body)))

        markdown = self.fetcher.fetch(URL, "markdown").content
        self.assertIn(
            f"**URL:** {URL}/10  \n**Date:** 2026-12-18  \n"
            f"**Forwarded from:** \\[Source\\] (<{original}>)\n\n## Post\n\nExample body",
            markdown,
        )
        plain = self.fetcher.fetch(URL, "text").content
        self.assertIn(
            f"URL: {URL}/10\nDate: 2026-12-18\n"
            f"Forwarded from: [Source] ({original})\n\nPost\n\nExample body",
            plain,
        )
        self.assertIn("**Forwarded from:** Unknown\n\n## Post", markdown)
        self.assertIn("Forwarded from: Unknown\n\nPost", plain)
        self.assertEqual(markdown.count("**Forwarded from:**"), 2)

    @patch("src.fetchers.telegram_feed.requests.get")
    @patch("src.fetchers.telegram_post.trafilatura.fetch_url")
    @patch("src.fetchers.telegram_post.trafilatura.extract_metadata")
    def test_feed_and_single_post_render_identical_message_blocks(self, metadata, download, get):
        metadata.return_value.date = "2026-12-18"
        metadata.return_value.author = "Example"
        message = post(10, """
            <div class="tgme_widget_message_forwarded_from">
              <a class="tgme_widget_message_forwarded_from_name"
                 href="https://t.me/source/42">Source</a>
            </div>
            <div class="tgme_widget_message_text">Line<br><br>Paragraph</div>
        """)
        get.return_value = response(page(message.replace(
            "Paragraph", 'Paragraph <a href="?q=%23topic">#topic</a>'
        )))
        download.return_value = message.replace("Paragraph", "Paragraph #topic")
        for fmt in ("markdown", "text"):
            with self.subTest(format=fmt):
                feed = self.fetcher.fetch(URL, fmt).content
                single = TelegramPostFetcher().fetch(URL + "/10", fmt).content
                self.assertEqual(feed.split("\n\n", 1)[1], single.split("\n\n", 1)[1])
                self.assertTrue(feed.endswith("Line\n\nParagraph #topic"))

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
