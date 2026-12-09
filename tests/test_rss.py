from xml.etree import ElementTree as ET

from fastapi.testclient import TestClient

from noticedeck.app import create_app
from noticedeck.db import connection
from noticedeck.posts import create_deck, create_post, delete_deck, rename_deck
from noticedeck.rss import render_rss
from noticedeck.settings import Settings

ORIGIN = "https://notices.example.test"
ATOM_LINK = "{http://www.w3.org/2005/Atom}link"


def _parse(response):
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/rss+xml; charset=utf-8"
    assert "set-cookie" not in response.headers
    root = ET.fromstring(response.content)
    assert root.tag == "rss" and root.attrib["version"] == "2.0"
    channel = root.find("channel")
    assert channel is not None
    return channel


def test_rss_without_membership_is_current_deck_only(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app, base_url=ORIGIN) as client:
        path = app.state.db_path
        volunteers = create_deck(path, "Volunteers", "Community volunteer notices")
        ops = create_deck(path, "Operations")
        general_id = create_post(path, "General announcement", "Hello", False)
        volunteer_id = create_post(path, "Volunteer announcement", "Hi", False, volunteers)
        create_post(path, "Operations announcement", "Thanks", False, ops)

        default = _parse(client.get("/rss.xml"))
        assert default.findtext("title") == "General"
        assert default.findtext("link") == f"{ORIGIN}/"
        assert default.find(ATOM_LINK).attrib["href"] == f"{ORIGIN}/rss.xml"
        assert [item.findtext("link") for item in default.findall("item")] == [
            f"{ORIGIN}/posts/{general_id}"
        ]

        scoped = _parse(client.get("/decks/volunteers/rss.xml"))
        assert scoped.findtext("title") == "Volunteers"
        assert scoped.findtext("description") == "Community volunteer notices"
        assert scoped.findtext("link") == f"{ORIGIN}/decks/volunteers"
        assert scoped.find(ATOM_LINK).attrib["href"] == f"{ORIGIN}/decks/volunteers/rss.xml"
        [item] = scoped.findall("item")
        assert item.findtext("title") == "Volunteer announcement"
        assert item.find("guid").attrib == {"isPermaLink": "true"}
        assert item.findtext("guid") == item.findtext("link") == f"{ORIGIN}/posts/{volunteer_id}"
        assert client.get("/decks/missing/rss.xml").status_code == 404


def test_rss_rename_and_delete_preserve_item_guid(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
        path = app.state.db_path
        create_deck(path, "Events")
        post_id = create_post(path, "Event update", "Meet at 12", True, "events")
        guid_before = _parse(client.get("/decks/events/rss.xml")).findtext("item/guid")
        rename_deck(path, "events", "Events and Meetings")
        rename_deck(path, "general", "Main Notices")

        alias = client.get("/decks/events/rss.xml")
        assert alias.status_code == 301
        assert alias.headers["location"] == "/decks/events-and-meetings/rss.xml"
        assert alias.headers["cache-control"] == "no-store"
        after = _parse(client.get(alias.headers["location"]))
        assert after.findtext("title") == "Events and Meetings"
        assert after.findtext("item/guid") == guid_before == f"{ORIGIN}/posts/{post_id}"
        assert client.get("/decks/general/rss.xml").headers["location"] == (
            "/decks/main-notices/rss.xml"
        )
        assert _parse(client.get("/rss.xml")).findtext("title") == "Main Notices"

        delete_deck(path, "events-and-meetings")
        assert client.get("/decks/events/rss.xml").status_code == 404
        assert client.get("/decks/events-and-meetings/rss.xml").status_code == 404
        assert _parse(client.get("/rss.xml")).findtext("item/guid") == guid_before


def test_rss_returns_newest_fifty_even_with_older_pinned_posts(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app, base_url=ORIGIN) as client:
        path = app.state.db_path
        with connection(path) as db:
            db.executemany(
                "INSERT INTO posts (title, body, pinned, created_at) VALUES (?, ?, 1, ?)",
                [(f"Old pinned {i}", "Pinned", 1700000000 + i) for i in range(55)],
            )
        create_post(path, "Brand new", "Current update", False)
        first, *others = _parse(client.get("/rss.xml")).findall("item")
        assert first.findtext("title") == "Brand new"
        assert len(others) == 49
        assert others[-1].findtext("title") == "Old pinned 6"


def test_renderer_escapes_xml_and_reader_html_and_formats_gmt():
    body = render_rss(
        {"name": "R&D <Team>", "description": "Local & public"},
        [
            {
                "id": 42,
                "title": "A & B \x01 <hello>",
                "body": "Coffee & crêpes \x00 <b>not HTML</b>",
                "created_at": "2026-12-09T10:11:12-05:00",
            }
        ],
        feed_url="https://test.invalid/feed/?scope=one&version=2",
        deck_url="https://test.invalid/deck/",
        item_url=lambda post_id: f"https://test.invalid/p/{post_id}/",
    )
    decoded = body.decode("utf-8")
    assert "<b>" not in decoded and "\x01" not in decoded and "\x00" not in decoded
    root = ET.fromstring(body)
    assert root.findtext("channel/title") == "R&D <Team>"
    assert root.find(f"channel/{ATOM_LINK}").attrib["href"].endswith("?scope=one&version=2")
    item = root.find("channel/item")
    assert item.findtext("title") == "A & B  <hello>"
    assert item.findtext("description") == "Coffee &amp; crêpes  &lt;b&gt;not HTML&lt;/b&gt;"
    assert item.findtext("pubDate") == "Wed, 09 Dec 2026 15:11:12 GMT"
