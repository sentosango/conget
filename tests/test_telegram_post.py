import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.core.cache import CacheManager
from src.core.types import FetchResult
from src.fetchers.telegram_post import TelegramPostFetcher


URL = "https://t.me/example/10"
ORIGINAL = "https://t.me/source/42"
FORWARDED = f"""
<div class="tgme_widget_message_forwarded_from">
  Forwarded from <a class="tgme_widget_message_forwarded_from_name" href="{ORIGINAL}">Source</a>
</div>"""


class TelegramPostTest(unittest.TestCase):
    def setUp(self):
        self.fetcher = TelegramPostFetcher()
        metadata = SimpleNamespace(author="Current channel", date="2026-12-18")
        for attr, value in (("extract_metadata", metadata), ("extract", "Post body")):
            patcher = patch(f"src.fetchers.telegram_post.trafilatura.{attr}", return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @patch("src.fetchers.telegram_post.trafilatura.fetch_url")
    def test_explicit_forward_in_all_formats(self, download):
        download.return_value = f'<div class="tgme_widget_message" data-post="example/10">{FORWARDED}</div>'
        result = json.loads(self.fetcher.fetch(URL, "json").content)
        self.assertTrue(result["is_forwarded"])
        self.assertEqual(result["forwarded_from"], {"name": "Source", "url": ORIGINAL})
        self.assertEqual(result["author"], "Current channel")
        self.assertEqual(result["url"], URL)
        self.assertEqual(result["text"], "Post body")
        self.assertIn(
            f"**Channel:** example  \n**URL:** {URL}  \n**Date:** 2026-12-18  \n"
            f"**Forwarded from:** Source (<{ORIGINAL}>)\n\n## Post",
            self.fetcher.fetch(URL, "markdown").content,
        )
        self.assertIn(f"Date: 2026-12-18\nForwarded from: Source ({ORIGINAL})",
                      self.fetcher.fetch(URL, "text").content)
        self.assertNotIn(ORIGINAL, self.fetcher.fetch(URL, "markdown", {"include_links": False}).content)

    @patch("src.fetchers.telegram_post.trafilatura.fetch_url")
    def test_post_body_keeps_telegram_line_breaks_and_paragraphs(self, download):
        download.return_value = """
            <div class="tgme_widget_message" data-post="example/10">
              <div class="tgme_widget_message_text">First line<br>Second line<br><br>Next <a href="https://example.com">paragraph</a></div>
            </div>
        """
        expected = "First line  \nSecond line\n\nNext [paragraph](https://example.com)"
        self.assertIn(expected, self.fetcher.fetch(URL, "markdown").content)
        self.assertEqual(json.loads(self.fetcher.fetch(URL, "json").content)["text"], expected)
        self.assertIn("Second line\n\nNext paragraph", self.fetcher.fetch(URL, "text").content)
        self.assertIn("Second line\n\nNext paragraph",
                      self.fetcher.fetch(URL, "markdown", {"include_links": False}).content)

    @patch("src.fetchers.telegram_post.trafilatura.fetch_url")
    def test_old_cache_does_not_hide_forward_metadata(self, download):
        download.return_value = f'<div class="tgme_widget_message" data-post="example/10">{FORWARDED}</div>'
        with tempfile.TemporaryDirectory() as directory, patch(
            "src.core.cache.user_cache_dir", return_value=directory
        ):
            manager = CacheManager(namespace="telegram-post")
            manager.set(manager.generate_key(URL, "json"), FetchResult(
                content="old output", url=URL, output_format="json", fetcher_name="telegram-post"
            ))
            for _ in range(2):
                result = self.fetcher.fetch_with_cache(URL, "json", cache_ttl=300)
                self.assertTrue(json.loads(result.content)["is_forwarded"])
        download.assert_called_once()

    @patch("src.fetchers.telegram_post.trafilatura.fetch_url")
    def test_forward_in_other_post_does_not_label_requested_post(self, download):
        download.return_value = (
            '<div class="tgme_widget_message" data-post="example/10">Body</div>'
            f'<div class="tgme_widget_message" data-post="example/11">{FORWARDED}</div>'
        )
        result = json.loads(self.fetcher.fetch(URL, "json").content)
        self.assertFalse(result["is_forwarded"])
        self.assertIsNone(result["forwarded_from"])
