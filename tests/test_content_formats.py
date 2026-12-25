import csv
import io
import json
import unittest
from html import unescape
from xml.etree import ElementTree as ET

from src.core.content_formats import format_content
from src.core.exceptions import FetchError


URL = 'https://example.com/?a=1&b="2"'
TEI_NS = {"tei": "http://www.tei-c.org/ns/1.0"}


class ContentFormatsTest(unittest.TestCase):
    def test_all_supported_mime_types_and_outputs(self):
        for mime, body in (
            ("text/plain", "\nПривет <script> &\r\n```\n"),
            ("application/json", '{"value": [1, null, "Привет <&"]}'),
            ("application/problem+json", '[false, "Привет"]'),
            ("text/markdown", "# Привет\n\n**<tag>**"),
            ("text/x-markdown", "**Привет**"),
            ("application/xml", '<root a="1">Привет &amp;</root>'),
            ("text/xml", "<root>Привет</root>"),
            ("text/csv", 'name,value\r\n"Привет, мир","row\ncontinued"\r\n'),
        ):
            with self.subTest(mime=mime):
                self.assertEqual(format_content(body, mime, "text", URL), body)
                markdown = format_content(body, mime, "markdown", URL)
                if "markdown" in mime:
                    self.assertEqual(markdown, body)
                else:
                    self.assertIn(body, markdown)
                    self.assertTrue(
                        markdown.startswith("````" if "```" in body else "```")
                    )
                html = format_content(body, mime, "html", URL)
                self.assertEqual(
                    unescape(html.removeprefix("<pre>\n").removesuffix("</pre>")), body
                )
                self.assertNotIn("<script>", html)
                xml = ET.fromstring(format_content(body, mime, "xmltei", URL))
                self.assertEqual(xml.findtext(".//tei:ab", namespaces=TEI_NS), body)
                json_content = format_content(body, mime, "json", URL)
                if "json" in mime:
                    self.assertEqual(json_content, body)
                else:
                    self.assertEqual(
                        json.loads(json_content),
                        {"url": URL, "mime": mime, "text": body},
                    )
                csv_content = format_content(body, mime, "csv", URL)
                if mime == "text/csv":
                    self.assertEqual(csv_content, body)
                else:
                    rows = list(csv.DictReader(io.StringIO(csv_content, newline="")))
                    self.assertEqual(rows, [{"url": URL, "mime": mime, "text": body}])

    def test_metadata_only_uses_normalized_mime_and_omits_body(self):
        fields = {"url": URL, "mime": "application/json"}
        for output_format in ("html", "markdown", "text", "xmltei", "json", "csv"):
            with self.subTest(output_format=output_format):
                rendered = format_content(
                    "private body",
                    " Application/JSON; Charset=UTF-8 ",
                    output_format,
                    URL,
                    True,
                )
                self.assertNotIn("private body", rendered)
                self.assertIn("application/json", rendered)
                if output_format == "json":
                    self.assertEqual(json.loads(rendered), fields)
                elif output_format == "csv":
                    self.assertEqual(
                        list(csv.DictReader(io.StringIO(rendered))), [fields]
                    )
                elif output_format == "xmltei":
                    xml = ET.fromstring(rendered)
                    self.assertIsNone(xml.find("tei:text", namespaces=TEI_NS))
                    self.assertEqual(
                        xml.findtext(".//tei:title", namespaces=TEI_NS), URL
                    )
                elif output_format == "html":
                    self.assertIn("a=1&amp;b=&quot;2&quot;", rendered)
                else:
                    self.assertTrue(rendered.startswith("---\n"))

    def test_invalid_content_has_a_fetch_error(self):
        for mime, body in (
            ("application/json", "{invalid}"),
            ("application/problem+json", "NaN"),
            ("application/xml", "<root>"),
            (
                "text/xml",
                '<!DOCTYPE x [<!ENTITY data SYSTEM "file:///example">]><x>&data;</x>',
            ),
            ("text/csv", '"unclosed'),
        ):
            with self.subTest(mime=mime, body=body):
                with self.assertRaisesRegex(
                    FetchError, f"Invalid {mime.replace('+', '[+]')}"
                ):
                    format_content(body, mime, "text", URL)
        with self.assertRaisesRegex(FetchError, "cannot be represented in XML"):
            format_content("\x00", "text/plain", "xmltei", URL)
        with self.assertRaisesRegex(FetchError, "Unsupported content type"):
            format_content("", "application/pdf", "text", URL)
        with self.assertRaisesRegex(FetchError, "Unsupported output format"):
            format_content("", "text/plain", "pdf", URL)
