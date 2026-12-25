import asyncio
import io
import sys
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from typer.testing import CliRunner

from src.cli.main import app, main_entry
from src.cli.mcp import analyze_urls_handler, fetch_url_handler
from src.conget import Conget
from src.core import short_links
from src.core.exceptions import CongetError
from src.fetchers.telegram_post import TelegramPostFetcher
from src.fetchers.vk_post import VKPostFetcher


SHORT = "https://bit.ly/example"
VK = "https://vk.com/wall-123_456"
TELEGRAM = "https://t.me/example/10"


class ShortLinkCommandsTest(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        self.runner = CliRunner()
        self.resolve = stack.enter_context(
            patch.object(short_links, "resolve_short_url", return_value=VK)
        )
        fetchers = {"vk-post": VKPostFetcher, "telegram-post": TelegramPostFetcher}
        for module in ("src.cli.fetch", "src.cli.analyze", "src.cli.mcp", "src.conget"):
            stack.enter_context(patch(f"{module}.get_fetchers", return_value=fetchers))
        for module in ("src.cli.fetch", "src.cli.mcp", "src.core.interfaces"):
            stack.enter_context(
                patch(
                    f"{module}.merge_cli_options",
                    side_effect=lambda _, options: options,
                )
            )
        self.vk_fetch = stack.enter_context(
            patch.object(
                VKPostFetcher,
                "fetch_with_cache",
                return_value=SimpleNamespace(content="VK"),
            )
        )
        self.telegram_fetch = stack.enter_context(
            patch.object(
                TelegramPostFetcher,
                "fetch_with_cache",
                return_value=SimpleNamespace(content="Telegram"),
            )
        )

    def test_fetch_selects_using_target_and_preserves_explicit_options(self):
        result = self.runner.invoke(
            app, ["fetch", SHORT, "--format", "json", "--no-cache"]
        )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(result.stdout.strip(), "VK")
        self.resolve.assert_called_once_with(SHORT)
        self.vk_fetch.assert_called_once_with(
            url=VK, output_format="json", cache_ttl=0, fetch_options=None
        )

    def test_explicit_fetcher_and_options_are_preserved(self):
        self.resolve.return_value = TELEGRAM
        with patch("src.cli.fetch.select_best_fetcher") as select:
            result = self.runner.invoke(
                app,
                [
                    "fetch",
                    SHORT,
                    "--fetcher",
                    "telegram-post",
                    "--format",
                    "text",
                    "--no-cache",
                    "--options",
                    '{"example": true}',
                ],
            )
        select.assert_not_called()
        self.assertEqual(result.exit_code, 0, result.output)
        self.resolve.assert_called_once_with(SHORT)
        self.telegram_fetch.assert_called_once_with(
            url=TELEGRAM,
            output_format="text",
            cache_ttl=0,
            fetch_options={"example": True},
        )

    def test_implicit_fetch_resolves_once(self):
        with (
            patch.object(
                sys, "argv", ["conget", SHORT, "--format", "text", "--no-cache"]
            ),
            redirect_stdout(io.StringIO()),
            self.assertRaises(SystemExit) as exit_context,
        ):
            main_entry()
        self.assertEqual(exit_context.exception.code, 0)
        self.resolve.assert_called_once_with(SHORT)
        self.vk_fetch.assert_called_once_with(
            url=VK, output_format="text", cache_ttl=0, fetch_options=None
        )

    def test_specialized_cli_rejects_incompatible_target(self):
        stderr = io.StringIO()
        with (
            patch.object(
                sys, "argv", ["conget-telegram-post", SHORT, "--format", "text"]
            ),
            redirect_stderr(stderr),
            self.assertRaises(SystemExit) as exit_context,
        ):
            TelegramPostFetcher.run_cli()
        self.assertEqual(exit_context.exception.code, 1)
        self.assertIn("cannot handle URL", stderr.getvalue())
        self.resolve.assert_called_once_with(SHORT)
        self.telegram_fetch.assert_not_called()
        self.vk_fetch.assert_not_called()

    def test_specialized_cli_fetches_matching_target(self):
        self.resolve.return_value = TELEGRAM
        args = ["conget-telegram-post", SHORT, "--format", "text", "--no-cache"]
        with (
            patch.object(sys, "argv", args),
            redirect_stdout(io.StringIO()),
            self.assertRaises(SystemExit) as exit_context,
        ):
            TelegramPostFetcher.run_cli()
        self.assertEqual(exit_context.exception.code, 0)
        self.resolve.assert_called_once_with(SHORT)
        self.telegram_fetch.assert_called_once_with(
            TELEGRAM, output_format="text", cache_ttl=0, fetch_options=None
        )

    def test_analyze_and_list_show_target_without_fetching_content(self):
        for args in (["analyze", SHORT], ["fetch", SHORT, "--list-fetchers"]):
            with self.subTest(args=args):
                self.resolve.reset_mock()
                result = self.runner.invoke(app, args)
                self.assertEqual(result.exit_code, 0, result.output)
                self.assertIn(VK, result.stdout)
                self.assertIn("vk-post", result.stdout)
                self.resolve.assert_called_once_with(SHORT)
        self.vk_fetch.assert_not_called()
        self.telegram_fetch.assert_not_called()

    def test_library_resolves_once_per_operation(self):
        client = Conget()
        with patch.object(
            VKPostFetcher, "fetch", return_value=SimpleNamespace(content="VK")
        ) as fetch:
            self.assertEqual(
                client.fetch(SHORT, "json", fetch_options={"example": True}), "VK"
            )
            fetch.assert_called_once_with(VK, "json", fetch_options={"example": True})
        self.resolve.assert_called_once_with(SHORT)
        self.resolve.reset_mock()
        self.assertEqual(client.select_fetcher(SHORT), "vk-post")
        self.resolve.assert_called_once_with(SHORT)
        self.resolve.reset_mock()
        self.assertEqual(client.analyze_url(SHORT)["url"], VK)
        self.resolve.assert_called_once_with(SHORT)

    def test_mcp_fetch_and_analyze_resolve_target(self):
        with patch("src.cli.mcp.get_default_cache_ttl", return_value=42):
            result = asyncio.run(fetch_url_handler({"url": SHORT, "format": "json"}))
        self.assertEqual(result[0].text, "VK")
        self.resolve.assert_called_once_with(SHORT)
        self.vk_fetch.assert_called_once_with(
            VK, "json", cache_ttl=42, fetch_options=None
        )
        self.resolve.reset_mock()
        result = asyncio.run(analyze_urls_handler({"urls": [SHORT]}))
        self.assertIn(VK, result[0].text)
        self.assertIn("vk-post", result[0].text)
        self.resolve.assert_called_once_with(SHORT)
        self.assertEqual(self.vk_fetch.call_count, 1)

    def test_resolution_error_reaches_caller_and_prevents_fetch(self):
        self.resolve.side_effect = CongetError("Redirect loop")
        for command in ("fetch", "analyze"):
            with self.subTest(command=command):
                result = self.runner.invoke(app, [command, SHORT])
                self.assertEqual(result.exit_code, 1)
                self.assertIn("Redirect loop", result.stderr)
        with self.assertRaisesRegex(CongetError, "Redirect loop"):
            Conget().fetch(SHORT)
        for handler, arguments in (
            (fetch_url_handler, {"url": SHORT, "format": "text"}),
            (analyze_urls_handler, {"urls": [SHORT]}),
        ):
            with self.subTest(handler=handler):
                result = asyncio.run(handler(arguments))
                self.assertIn("Redirect loop", result[0].text)
        self.vk_fetch.assert_not_called()
        self.telegram_fetch.assert_not_called()
