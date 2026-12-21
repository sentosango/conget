import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from src.cli.main import main_entry
from src.core.types import FetchResult
from src.fetchers.telegram_post import TelegramPostFetcher, cli as telegram_post_cli

URL = "https://t.me/example/10"


class NoCacheTest(unittest.TestCase):
    def test_main_and_specialized_cli_bypass_cache_reads_and_writes(self):
        cases = (
            ("main", main_entry, ["conget", "fetch", URL]),
            ("implicit", main_entry, ["conget", URL]),
            ("specialized", telegram_post_cli, ["conget-telegram-post", URL]),
        )
        for name, entry, args in cases:
            with self.subTest(cli=name), tempfile.TemporaryDirectory() as temp, patch(
                "src.core.cache.user_cache_dir", return_value=temp
            ), patch("src.cli.fetch.get_default_cache_ttl", return_value=300), patch(
                "src.core.config.get_default_cache_ttl", return_value=300
            ), patch("src.cli.fetch.get_fetchers", return_value={"telegram-post": TelegramPostFetcher}), patch(
                "src.cli.fetch.merge_cli_options", return_value={}
            ), patch("src.core.interfaces.merge_cli_options", return_value={}), patch(
                "src.core.config.get_default_format", return_value="markdown"
            ), patch.object(TelegramPostFetcher, "fetch") as fetch:
                def run_cli(*options):
                    output = io.StringIO()
                    with patch.object(sys, "argv", args + list(options)), redirect_stdout(output):
                        try:
                            entry()
                        except SystemExit as exc:
                            self.assertEqual(exc.code, 0)
                    return output.getvalue().strip()

                def result(content):
                    return FetchResult(
                        content=content, url=URL, output_format="markdown", fetcher_name="telegram-post"
                    )

                fetch.side_effect = [result("fresh first"), result("cached"), result("fresh again")]
                self.assertEqual(run_cli("--format", "markdown", "--no-cache"), "fresh first")
                self.assertEqual(list(Path(temp).iterdir()), [])
                self.assertEqual(run_cli("--format", "markdown"), "cached")
                saved = {f: f.read_bytes() for f in Path(temp).rglob("*.json")}
                self.assertEqual(len(saved), 1)
                self.assertEqual(run_cli("--format", "markdown", "--no-cache"), "fresh again")
                self.assertEqual({f: f.read_bytes() for f in Path(temp).rglob("*.json")}, saved)
                self.assertEqual(run_cli("--format", "markdown"), "cached")
                self.assertEqual(fetch.call_count, 3)
