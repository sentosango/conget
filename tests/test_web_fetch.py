"""Exercise generic fetchers against a real local HTTP server."""

import asyncio
import json
import threading
from contextlib import redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from src.cli.fetch import fetch
from src.cli.mcp import fetch_url_handler
from src.conget import Conget


class WebFetchTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def serve(self):
                cls.calls.append(self.command)
                mime, body = {
                    "/json": ("application/json", b'{"test": 42}'),
                    "/pdf": ("application/pdf", b"%PDF"),
                    "/readme.md": ("text/plain", b"# Hello"),
                    "/plain": ("text/plain", b"a < b"),
                }[self.path]
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command == "GET":
                    self.wfile.write(body)

            do_HEAD = do_GET = serve

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.url = f"http://127.0.0.1:{server.server_port}"
        cls.addClassCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.shutdown)

    def setUp(self):
        self.calls.clear()

    def test_cli_rejects_before_get(self):
        for path, reason in [
            ("/pdf", "application/pdf"),
            ("/json", "3 bytes"),
            ("/readme.md", "3 bytes"),
        ]:
            with self.subTest(path=path):
                error = StringIO()
                with redirect_stderr(error), self.assertRaises(SystemExit) as caught:
                    fetch(self.url + path, options='{"max_bytes": 3}', no_cache=True)
                self.assertEqual(caught.exception.code, 1)
                self.assertIn(reason, error.getvalue())
                self.assertIn("HEAD", self.calls)
                self.assertNotIn("GET", self.calls)

    def test_library_selects_by_format(self):
        client = Conget()
        self.assertEqual(
            json.loads(client.fetch(self.url + "/json", format="json")), {"test": 42}
        )
        self.assertEqual(self.calls, ["HEAD", "GET"])
        with patch("src.conget.get_default_format", return_value="html"):
            self.assertIn("a &lt; b", client.fetch(self.url + "/plain"))
        self.assertEqual(
            client.fetch(self.url + "/readme.md", format="markdown"), "# Hello"
        )

    @patch("src.cli.mcp.get_default_cache_ttl", return_value=0)
    def test_mcp(self, _ttl):
        result = asyncio.run(
            fetch_url_handler({"url": self.url + "/plain", "format": "json"})
        )
        self.assertEqual(json.loads(result[0].text)["text"], "a < b")
        self.assertEqual(self.calls, ["HEAD", "GET"])
