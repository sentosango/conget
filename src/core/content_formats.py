"""Render non-HTML response bodies without extracting or discarding their data."""

import csv
import io
import json
import re
from html import escape
from xml.etree import ElementTree as ET

from src.core.exceptions import FetchError


_MARKDOWN_TYPES = {"text/markdown", "text/x-markdown"}
_XML_TYPES = {"application/xml", "text/xml"}
_OUTPUT_FORMATS = {"html", "markdown", "text", "xmltei", "json", "csv"}


class _NoDTDTreeBuilder(ET.TreeBuilder):
    def doctype(self, name: str, public_id: str | None, system_id: str | None) -> None:
        raise ValueError("document type declarations are unsupported")


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"{value} is not a JSON value")


def format_content(
    body: str, mime: str, output_format: str, url: str, only_metadata: bool = False
) -> str:
    """Render a supported response body, or just its URL and media type."""
    mime = mime.partition(";")[0].strip().lower()
    is_json = mime == "application/json" or mime.endswith("+json")
    if not is_json and mime not in _MARKDOWN_TYPES | _XML_TYPES | {
        "text/plain",
        "text/csv",
    }:
        raise FetchError(f"Unsupported content type: {mime or '(empty)'}")
    if output_format not in _OUTPUT_FORMATS:
        raise FetchError(f"Unsupported output format: {output_format}")

    metadata = {"url": url, "mime": mime}
    if not only_metadata:
        try:
            if is_json:
                json.loads(
                    body,
                    parse_int=str,
                    parse_float=str,
                    parse_constant=_reject_json_constant,
                )
            elif mime in _XML_TYPES:
                ET.fromstring(body, parser=ET.XMLParser(target=_NoDTDTreeBuilder()))
            elif mime == "text/csv":
                for _ in csv.reader(io.StringIO(body, newline=""), strict=True):
                    pass
        except (ValueError, ET.ParseError, csv.Error, RecursionError) as exc:
            raise FetchError(f"Invalid {mime} content: {exc}") from exc

    if output_format == "json":
        if only_metadata:
            return json.dumps(metadata, ensure_ascii=False)
        if is_json:
            return body
        return json.dumps({**metadata, "text": body}, ensure_ascii=False)

    if output_format == "csv":
        if not only_metadata and mime == "text/csv":
            return body
        row = metadata if only_metadata else {**metadata, "text": body}
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)
        return output.getvalue()

    if output_format == "xmltei":
        root = ET.Element("TEI", xmlns="http://www.tei-c.org/ns/1.0")
        file_desc = ET.SubElement(ET.SubElement(root, "teiHeader"), "fileDesc")
        ET.SubElement(ET.SubElement(file_desc, "titleStmt"), "title").text = url
        ET.SubElement(ET.SubElement(file_desc, "publicationStmt"), "p").text = mime
        ET.SubElement(ET.SubElement(file_desc, "sourceDesc"), "p").text = url
        if not only_metadata:
            text = ET.SubElement(root, "text")
            ET.SubElement(ET.SubElement(text, "body"), "ab").text = body
        result = ET.tostring(root, encoding="unicode").replace("\r", "&#13;")
        try:
            ET.fromstring(result)
        except (ET.ParseError, UnicodeError) as exc:
            raise FetchError(
                "Content contains characters that cannot be represented in XML"
            ) from exc
        return result

    if output_format == "html":
        if only_metadata:
            return (
                "<dl>"
                + "".join(
                    f"<dt>{key}</dt><dd>{escape(value)}</dd>"
                    for key, value in metadata.items()
                )
                + "</dl>"
            )
        escaped_body = escape(body).replace("\r", "&#13;")
        return f"<pre>\n{escaped_body}</pre>"

    if only_metadata:
        fields = "\n".join(
            f"{key}: {json.dumps(value, ensure_ascii=False)}"
            for key, value in metadata.items()
        )
        return f"---\n{fields}\n---"
    if output_format == "text" or mime in _MARKDOWN_TYPES:
        return body

    fence = "`" * max(3, 1 + max(map(len, re.findall(r"`+", body)), default=0))
    language = "json" if is_json else "xml" if mime in _XML_TYPES else ""
    if mime == "text/csv":
        language = "csv"
    separator = "" if body.endswith("\n") else "\n"
    return f"{fence}{language}\n{body}{separator}{fence}"
