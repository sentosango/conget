"""Offline tests using real HTTP header parsing and simulated sockets."""

import io
import socket
import unittest
from unittest.mock import MagicMock, patch

from src.core.exceptions import CongetError
from src.core.short_links import resolve_short_url


def addresses(*ips, port=443):
    return [
        (
            socket.AF_INET6 if ":" in ip else socket.AF_INET,
            socket.SOCK_STREAM,
            6,
            "",
            (ip, port),
        )
        for ip in ips
    ]


class ShortLinkTests(unittest.TestCase):
    def setUp(self):
        self.dns = self.enterContext(patch("socket.getaddrinfo"))
        self.dns.side_effect = lambda host, port, **kw: addresses("8.8.8.8", port=port)
        self.socket = self.enterContext(patch("socket.socket"))
        self.tls = self.enterContext(patch("ssl.create_default_context")).return_value
        self.tls.wrap_socket.side_effect = lambda sock, **kw: sock

    def responses(self, *locations, status=302):
        sockets = []
        for location in locations:
            sock = MagicMock()
            header = f"Location: {location}\r\n" if location is not None else ""
            stream = io.BytesIO(f"HTTP/1.1 {status} Test\r\n{header}\r\nbody".encode())
            stream.read = MagicMock(side_effect=AssertionError("Read response body"))
            sock.makefile.return_value = stream
            sockets.append(sock)
        self.socket.side_effect = sockets
        return sockets

    def test_passthrough(self):
        for host in ("vk.cc.example.org", "sub.bit.ly", "example.com", "notvk.cc"):
            url = f"https://{host}/?url=https://vk.cc/x"
            self.assertEqual(resolve_short_url(url), url)
        self.dns.assert_not_called()
        self.socket.assert_not_called()

    def test_vk_pinned_transport(self):
        target = "https://vk.com/wall-1_2?x=1#post"
        (sock,) = self.responses(target)
        self.assertEqual(resolve_short_url("https://VK.CC/a?b=1#fragment"), target)
        sock.connect.assert_called_once_with(("8.8.8.8", 443))
        self.tls.wrap_socket.assert_called_once_with(sock, server_hostname="vk.cc")
        self.assertEqual(self.dns.call_count, 2)
        self.assertEqual(self.socket.call_count, 1)
        request = sock.sendall.call_args.args[0]
        self.assertIn(b"GET /a?b=1 HTTP/1.1", request)
        self.assertIn(b"Host: VK.CC", request)
        self.assertNotIn(b"Authorization", request)
        self.assertNotIn(b"Cookie", request)
        sock.close.assert_called_once()

    def test_vk_public_location(self):
        self.responses(
            "https://vkontakte.ru/away.php?cc_key=x&to=https%3A%2F%2Fvk.ru%2Fwall-1_2%23post"
        )
        self.assertEqual(
            resolve_short_url("https://vk.cc/x"), "https://vk.ru/wall-1_2#post"
        )
        self.assertEqual(self.socket.call_count, 1)

    def test_vk_unavailable_or_unsafe_target(self):
        for path in (
            "/",
            "/cc?act=go&key=x",
            "/away.php?cc_key=y&to=https://example.com",
            "/away.php?cc_key=x&to=https://localhost/",
        ):
            self.responses("https://vkontakte.ru" + path)
            self.dns.side_effect = lambda host, port, **kw: addresses(
                "127.0.0.1" if host == "localhost" else "8.8.8.8"
            )
            with self.assertRaises(CongetError):
                resolve_short_url("https://vk.cc/x")

    def test_five_redirects(self):
        target = "https://t.me/channel/42"
        sockets = self.responses(
            "/b",
            "//t.co/c",
            "https://tinyurl.com/d",
            "https://vk.cc/e",
            target,
            status=307,
        )
        self.assertEqual(resolve_short_url("http://bit.ly/a"), target)
        sockets[0].connect.assert_called_once_with(("8.8.8.8", 80))
        self.assertEqual(self.tls.wrap_socket.call_count, 2)

    def test_limit_and_cycle(self):
        self.responses("/1", "/2", "/3", "/4", "/5")
        with self.assertRaisesRegex(CongetError, "5 redirects"):
            resolve_short_url("https://bit.ly/0")
        self.responses("/1", "/0#new")
        with self.assertRaisesRegex(CongetError, "loop"):
            resolve_short_url("https://bit.ly/0")

    def test_no_public_redirect(self):
        for status, location in [
            (200, None),
            (403, None),
            (404, None),
            (302, None),
            (302, ""),
            (302, "/x\r\nLocation: /y"),
        ]:
            self.responses(location, status=status)
            with self.assertRaises(CongetError):
                resolve_short_url("https://t.co/x")

    def test_invalid_targets(self):
        for location in (
            "https:///bad",
            "ftp://example.org",
            "javascript:alert(1)",
            "https://a:b@vk.com",
            "https://vk.com:65536",
            "https://[bad",
            "https://a\\@b",
        ):
            with self.subTest(location=location):
                self.responses(location)
                with self.assertRaises(CongetError):
                    resolve_short_url("https://vk.cc/a")

    def test_reject_credentials_before_connect(self):
        with self.assertRaises(CongetError):
            resolve_short_url("https://user:secret@bit.ly/a")
        self.socket.assert_not_called()

    def test_reject_any_unsafe_dns_answer(self):
        for ip in (
            "127.0.0.1",
            "::1",
            "::ffff:10.0.0.1",
            "169.254.169.254",
            "100.64.0.1",
            "224.0.0.1",
            "fc00::1",
        ):
            self.dns.side_effect = [addresses("8.8.8.8", ip)]
            with self.assertRaises(CongetError):
                resolve_short_url("https://vk.cc/a")
        self.socket.assert_not_called()

    def test_reject_private_destination(self):
        self.responses("https://example.com")
        self.dns.side_effect = [addresses("8.8.8.8"), addresses("192.168.0.1")]
        with self.assertRaises(CongetError):
            resolve_short_url("https://bit.ly/x")
        self.assertEqual(self.socket.call_count, 1)

    def test_network_failures(self):
        self.socket.return_value.connect.side_effect = TimeoutError("timeout")
        with self.assertRaisesRegex(CongetError, "timeout"):
            resolve_short_url("https://t.co/a")
        self.dns.side_effect = socket.gaierror("DNS failed")
        with self.assertRaisesRegex(CongetError, "DNS failed"):
            resolve_short_url("https://t.co/a")
