"""Render public deck notices as RSS 2.0."""

import re
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from email.utils import format_datetime
from html import escape
from xml.etree import ElementTree as ET

ATOM = "http://www.w3.org/2005/Atom"
_XML_INVALID = re.compile(r"[^\u0009\u000a\u000d\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")

ET.register_namespace("atom", ATOM)


def _xml_text(value: str) -> str:
    return _XML_INVALID.sub("", value)


def _add(node: ET.Element, tag: str, value: str, **attributes: str) -> None:
    ET.SubElement(node, tag, attributes).text = _xml_text(value)


def render_rss(
    deck: Mapping,
    posts: Iterable[Mapping],
    *,
    feed_url: str,
    deck_url: str,
    item_url: Callable[[int], str],
) -> bytes:
    """Build an RSS feed using caller-supplied absolute canonical URLs."""
    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")
    _add(channel, "title", deck["name"])
    _add(channel, "link", deck_url)
    _add(channel, "description", deck.get("description") or f"Latest notices from {deck['name']}.")
    ET.SubElement(
        channel, f"{{{ATOM}}}link", {"href": feed_url, "rel": "self", "type": "application/rss+xml"}
    )

    # Feeds are chronological regardless of the website's pinned display order.
    dated = [(datetime.fromisoformat(post["created_at"]).astimezone(UTC), post) for post in posts]
    dated.sort(key=lambda pair: (pair[0], pair[1]["id"]), reverse=True)
    for published, post in dated:
        item = ET.SubElement(channel, "item")
        url = item_url(post["id"])
        _add(item, "title", post["title"])
        _add(item, "link", url)
        _add(item, "guid", url, isPermaLink="true")
        _add(item, "pubDate", format_datetime(published, usegmt=True))
        # Description is HTML in many readers; encode user text before XML serialization.
        _add(item, "description", escape(_xml_text(post["body"])))

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
