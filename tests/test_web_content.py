"""Offline tests for web content downloads."""

import unittest
from unittest.mock import MagicMock, patch

import requests

from src.core.exceptions import FetchError
from src.core.web_content import download_content

URL = "https://example.org/start"


def response(mime="text/plain", status=200, chunks=(b"ok",), **headers):
    result = MagicMock(spec=requests.Response)
    result.__enter__.return_value = result
    result.headers = headers
    if mime is not None:
        result.headers["Content-Type"] = mime
    result.status_code = status
    result.iter_content.return_value = iter(chunks)
    if status >= 400:
        result.raise_for_status.side_effect = requests.HTTPError(f"HTTP {status}")
    return result


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.head = self.enterContext(patch("requests.head", return_value=response()))
        self.get = self.enterContext(patch("requests.get", return_value=response()))

    def test_supported_types_and_charset(self):
        for mime in (
            "text/html",
            "application/xhtml+xml",
            "text/plain",
            "application/json",
            "application/problem+json",
            "text/markdown",
            "text/x-markdown",
            "application/xml",
            "text/xml",
            "text/csv",
        ):
            with self.subTest(mime=mime):
                self.head.return_value = response(None)
                self.get.return_value = response(
                    mime.upper() + '; Charset="windows-1251"',
                    chunks=("текст".encode("cp1251"),),
                )
                self.assertEqual(download_content(URL), (mime, "текст"))

    def test_redirects_tls_timeout_and_stream(self):
        download_content(URL, no_ssl=True, timeout=7)
        self.head.assert_called_once_with(
            URL, allow_redirects=True, verify=False, timeout=7
        )
        self.get.assert_called_once_with(
            URL, allow_redirects=True, verify=False, timeout=7, stream=True
        )
        self.head.return_value.iter_content.assert_not_called()
        self.get.return_value.__exit__.assert_called_once()

    def test_head_fallback(self):
        for status in (403, 405, 501):
            self.head.return_value = response("image/png", status)
            self.get.return_value = response(chunks=(b"\xc3", b"\xa9"))
            self.assertEqual(download_content(URL, max_bytes=2), ("text/plain", "é"))

    def test_preflight_rejection(self):
        for head in (
            response("image/png"),
            response(status=404),
            response(**{"Content-Length": "11"}),
        ):
            self.head.return_value = head
            with self.assertRaises(FetchError):
                download_content(URL, max_bytes=10)
            self.get.assert_not_called()

    def test_get_rechecks_headers(self):
        for get in (
            response("application/pdf"),
            response(None),
            response(status=500),
            response(**{"Content-Length": "11"}),
            response(**{"Content-Length": "-1"}),
        ):
            self.get.return_value = get
            with self.assertRaises(FetchError):
                download_content(URL, max_bytes=10)
            get.iter_content.assert_not_called()

    def test_decompressed_size_stops_stream(self):
        def chunks():
            yield b"12"
            yield b"34"
            self.fail("Read past limit")

        self.get.return_value = response(
            chunks=chunks(), **{"Content-Length": "2", "Content-Encoding": "gzip"}
        )
        with self.assertRaisesRegex(FetchError, "3 bytes"):
            download_content(URL, max_bytes=3)
        self.get.return_value.__exit__.assert_called_once()

    def test_decode_errors(self):
        for charset in ("invalid-charset", "utf-8"):
            self.get.return_value = response(
                f"text/plain; charset={charset}", chunks=(b"\xff",)
            )
            with self.assertRaisesRegex(FetchError, "charset"):
                download_content(URL)

    def test_request_errors(self):
        self.get.return_value.iter_content.side_effect = requests.Timeout("timeout")
        with self.assertRaisesRegex(FetchError, "timeout"):
            download_content(URL)
        self.head.side_effect = requests.TooManyRedirects("redirect loop")
        with self.assertRaisesRegex(FetchError, "redirect loop"):
            download_content(URL)
