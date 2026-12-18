"""Offline contracts for explicit VK HTTP rate limits."""

from datetime import UTC, datetime
from email.utils import format_datetime
from unittest import TestCase
from unittest.mock import patch

import requests
from typer import Typer
from typer.testing import CliRunner

from src.cli.fetch import fetch
from src.conget import Conget
from src.core.exceptions import FetchError, RateLimitError
from src.fetchers.vk_wall import VKWallFetcher


URL = "https://vk.ru/wall-123"
STATE = {"owner_id": -123, "cursor": "10", "token": "anonym.fixture-token",
         "expires_at": 4102444800}


def response(status, retry_after=None):
    result = requests.Response()
    result.status_code = status
    if retry_after is not None:
        result.headers["Retry-After"] = retry_after
    return result


class RateLimitTests(TestCase):
    def test_parses_seconds_http_date_and_unknown(self):
        now = datetime(2026, 12, 18, tzinfo=UTC)
        future = format_datetime(now.replace(second=20), usegmt=True)
        past = format_datetime(now.replace(year=2025), usegmt=True)
        with patch("src.fetchers.vk_wall.datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            for header, expected in [
                (" 14 ", 14), ("0", 0), (future, 20), (past, 0),
                (None, None), ("invalid", None), ("-20", None),
            ]:
                with self.subTest(header=header), patch(
                    "src.fetchers.vk_wall.requests.get",
                    return_value=response(429, header),
                ) as get:
                    with self.assertRaises(RateLimitError) as caught:
                        VKWallFetcher().fetch(URL, "markdown")
                    self.assertEqual(caught.exception.retry_after_seconds, expected)
                    get.assert_called_once()

    @patch("src.fetchers.vk_wall.requests.get")
    @patch("src.fetchers.vk_wall.requests.post")
    def test_continuation_does_not_retry_or_reload(self, post, get):
        post.return_value = response(429, "12")
        with self.assertRaises(RateLimitError) as caught:
            VKWallFetcher().fetch(URL, "json", {"continuation": STATE})
        self.assertEqual(caught.exception.retry_after_seconds, 12)
        post.assert_called_once()
        get.assert_not_called()

    @patch("src.fetchers.vk_wall.requests.get", return_value=response(503, "12"))
    def test_other_http_failure_is_not_a_rate_limit(self, get):
        with self.assertRaises(FetchError):
            VKWallFetcher().fetch(URL, "text")
        get.assert_called_once()

    @patch("src.fetchers.vk_wall.requests.get", return_value=response(429))
    def test_python_api_preserves_error_type(self, get):
        with self.assertRaises(RateLimitError):
            Conget().fetch(URL, format="json")
        get.assert_called_once()

    def test_both_cli_entrypoints_keep_stdout_empty_in_all_formats(self):
        generic_app = Typer()
        generic_app.command()(fetch)
        standalone_invoke = None

        def capture_app(app):
            nonlocal standalone_invoke
            standalone_invoke = app

        with patch.object(Typer, "__call__", autospec=True, side_effect=capture_app):
            VKWallFetcher.run_cli()
        runner = CliRunner()
        for app in (generic_app, standalone_invoke):
            for fmt in ("json", "text", "markdown"):
                with self.subTest(app=app, fmt=fmt), patch.object(
                    VKWallFetcher, "fetch_with_cache", side_effect=RateLimitError(12)
                ):
                    result = runner.invoke(app, [URL, "--format", fmt])
                    self.assertEqual(result.exit_code, 75, result.output)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(result.stderr, "rate_limited: HTTP 429 retry_after_seconds=12\n")
