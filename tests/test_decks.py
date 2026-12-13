import re
import sqlite3

import pytest
from fastapi.testclient import TestClient

from noticedeck.app import create_app
from noticedeck.db import connection
from noticedeck.posts import create_deck, delete_deck, get_deck, get_post, list_decks, list_posts
from noticedeck.settings import Settings

ORIGIN = "https://noticedeck.test"


def _csrf(response):
    match = re.search(r'name="csrf" value="([^"]+)"', response.text)
    assert match
    return match[1]


@pytest.fixture
def publisher(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
        setup_code = (tmp_path / "setup-code.txt").read_text().strip()
        result = client.post(
            "/login",
            data={
                "csrf": _csrf(client.get("/login")),
                "username": "NoticeDeck",
                "password": "NoticeDeck",
                "setup_code": setup_code,
            },
        )
        assert result.headers["Location"] == "/admin/password"
        password = "A better NoticeDeck password"
        change = client.post(
            "/admin/password",
            data={
                "csrf": _csrf(client.get("/admin/password")),
                "password": password,
                "confirmation": password,
            },
        )
        assert change.headers["Location"] == "/admin"
        yield client, _csrf(client.get("/admin")), app.state.db_path


def _create(client, token, name, description=""):
    return client.post(
        "/admin/decks", data={"csrf": token, "name": name, "description": description}
    )


def _rename(client, token, slug, name):
    return client.post(f"/admin/decks/{slug}/rename", data={"csrf": token, "name": name})


def _publish(client, token, slug, title, pinned=""):
    return client.post(
        "/admin/posts",
        data={
            "csrf": token,
            "deck_slug": slug,
            "title": title,
            "body": "Test body",
            "pinned": pinned,
        },
    )


def test_migrate_pre_deck_database_and_keep_notice_ids(tmp_path):
    file = tmp_path / "noticedeck.sqlite3"
    with sqlite3.connect(file) as db:
        db.executescript("""
            CREATE TABLE posts (
                id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
                pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
                created_at INTEGER NOT NULL
            );
            CREATE INDEX posts_feed_order ON posts (pinned DESC, created_at DESC, id DESC);
            INSERT INTO posts VALUES (90, 'Legacy notice', 'Kept in the default deck', 1, 1740000000);
        """)
    settings = Settings(data_dir=tmp_path)
    for _ in range(2):
        app = create_app(settings)
        with TestClient(app, base_url=ORIGIN) as client:
            assert "Legacy notice" in client.get("/").text
            assert "Kept in the default deck" in client.get("/posts/90").text
            assert get_deck(file, "general")["is_default"] is True
            [legacy] = list_posts(file)
            assert (legacy["id"], legacy["deck_slug"], legacy["pinned"]) == (90, "general", True)
    with sqlite3.connect(file) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_create_and_publish_on_independent_decks(publisher):
    client, token, path = publisher
    assert _create(client, token, "Club News", "For club members").status_code == 303
    assert _create(client, token, "Team Alerts").status_code == 303
    club = get_deck(path, "club-news")
    alerts = get_deck(path, "team-alerts")
    assert club and alerts and club["channel"] != alerts["channel"]
    assert client.get("/admin/decks/team-alerts").status_code == 200
    assert _publish(client, token, "club-news", "Pinned Club", pinned="true").status_code == 303
    assert _publish(client, token, "club-news", "Newest Club").headers["Location"] == (
        "/admin/notices/club-news"
    )
    assert _publish(client, token, "team-alerts", "Team Test").status_code == 303

    assert "Newest Club" not in client.get("/").text
    club_feed = client.get("/decks/club-news")
    assert club_feed.status_code == 200
    assert club_feed.text.index("Pinned Club") < club_feed.text.index("Newest Club")
    assert "Team Test" not in club_feed.text
    assert "Team Test" in client.get("/decks/team-alerts").text
    assert "Newest Club" in client.get("/posts/2").text
    assert get_post(path, 2)["deck_slug"] == "club-news"
    assert client.get("/decks/missing-deck").status_code == 404
    assert client.get("/admin/decks/missing-deck").status_code == 404
    assert _publish(client, token, "missing-deck", "Never posted").status_code == 404

    indexed = {deck["slug"]: deck for deck in list_decks(path, include_latest=True)}
    assert indexed["club-news"]["latest_post"]["title"] == "Newest Club"
    assert indexed["general"]["latest_post"] is None
    assert "Newest Club" in client.get("/admin").text


def test_rename_updates_slug_preserves_channel_and_reserves_alias(publisher):
    client, token, path = publisher
    assert _create(client, token, "Club News").status_code == 303
    original = get_deck(path, "club-news")
    assert _publish(client, token, "club-news", "Club post").status_code == 303

    assert _rename(client, token, "club-news", "Café Notices").status_code == 303
    canonical = get_deck(path, "cafe-notices")
    assert canonical["channel"] == original["channel"]
    assert canonical["id"] == original["id"]
    alias = client.get("/decks/club-news")
    assert alias.status_code == 301
    assert alias.headers["location"] == "/decks/cafe-notices"
    assert alias.headers["cache-control"] == "no-store"
    assert get_post(path, 1)["deck_slug"] == "cafe-notices"
    assert "Club post" in client.get("/posts/1").text
    assert client.get("/admin/decks/club-news").headers["Location"] == "/admin/decks/cafe-notices"

    assert _create(client, token, "Club News").status_code == 409
    assert _create(client, token, "Cafe Notices").status_code == 409
    assert _rename(client, token, "cafe-notices", "Club News").status_code == 303
    assert client.get("/decks/cafe-notices").headers["Location"] == "/decks/club-news"
    assert get_deck(path, "club-news")["channel"] == original["channel"]


@pytest.mark.parametrize("destination_already_pinned", [False, True])
def test_delete_moves_pinned_notice_without_replacing_destination_pin(
    publisher, destination_already_pinned
):
    client, token, path = publisher
    assert _create(client, token, "Temporary").status_code == 303
    assert (
        _publish(
            client,
            token,
            "general",
            "Default notice",
            pinned="true" if destination_already_pinned else "",
        ).status_code
        == 303
    )
    assert _publish(client, token, "temporary", "Moving pin", pinned="true").status_code == 303
    assert (
        client.post(
            "/admin/decks/temporary/delete", data={"csrf": token, "confirm_delete": "yes"}
        ).status_code
        == 303
    )
    posts = list_posts(path)
    assert {post["title"] for post in posts} == {"Moving pin", "Default notice"}
    assert [post["title"] for post in posts if post["pinned"]] == [
        "Default notice" if destination_already_pinned else "Moving pin"
    ]


def test_delete_moves_notices_and_retains_all_slug_reservations(publisher):
    client, token, path = publisher
    assert _rename(client, token, "general", "Team Updates").status_code == 303
    assert client.get("/").status_code == 200
    assert client.get("/decks/general").headers["Location"] == "/decks/team-updates"
    assert _create(client, token, "Temporary").status_code == 303
    assert _rename(client, token, "temporary", "Retiring Deck").status_code == 303
    assert _publish(client, token, "retiring-deck", "Retained notice").status_code == 303

    removed = client.post("/admin/decks/retiring-deck/delete", data={"csrf": token})
    assert removed.status_code == 400
    assert client.get("/decks/retiring-deck").status_code == 200
    assert (
        client.post(
            "/admin/decks/team-updates/delete",
            data={"csrf": token, "confirm_delete": "yes"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/admin/decks/retiring-deck/delete",
            data={"csrf": token, "confirm_delete": "yes"},
        ).status_code
        == 303
    )

    assert get_deck(path, "team-updates")["is_default"]
    assert client.get("/decks/retiring-deck").status_code == 404
    assert client.get("/decks/temporary").status_code == 404
    assert "Retained notice" in client.get("/").text
    assert "Retained notice" in client.get("/posts/1").text
    assert get_post(path, 1)["deck_slug"] == "team-updates"
    assert [deck["name"] for deck in list_decks(path)] == ["Team Updates"]
    assert _create(client, token, "Temporary").status_code == 409
    assert _create(client, token, "Retiring Deck").status_code == 409
    assert _create(client, token, "General").status_code == 409


def test_deck_actions_require_admin_and_csrf(publisher):
    client, _, path = publisher
    protected = [
        ("/admin/decks", {"name": "Board"}),
        ("/admin/decks/general/rename", {"name": "Other"}),
        ("/admin/decks/general/delete", {"confirm_delete": "yes"}),
    ]
    with TestClient(client.app, base_url=ORIGIN, follow_redirects=False) as stranger:
        for route, form in protected:
            denied = stranger.post(route, data=form)
            assert denied.headers["Location"] == "/login"
    for route, form in protected:
        assert client.post(route, data={**form, "csrf": "invalid"}).status_code == 403
    assert get_deck(path, "general")["name"] == "General"
    assert len(list_decks(path)) == 1


def test_private_notice_totals_are_uncapped_and_follow_deck_deletion(publisher):
    _, _, path = publisher
    create_deck(path, "Announcements")
    create_deck(path, "Empty")
    deck = get_deck(path, "announcements")
    with connection(path) as db:
        db.executemany(
            "INSERT INTO posts (title, body, pinned, created_at, deck_id) VALUES (?, '', ?, ?, ?)",
            [(f"Notice {i}", int(i == 0), 1700000000 + i, deck["id"]) for i in range(61)],
        )
        db.execute("INSERT INTO posts (title, body, created_at) VALUES ('Existing default', '', 1)")
    assert len(list_posts(path, deck["id"])) == 50
    assert {row["slug"]: row["notice_count"] for row in list_decks(path, include_latest=True)} == {
        "general": 1,
        "announcements": 61,
        "empty": 0,
    }
    assert all("notice_count" not in row for row in list_decks(path))
    delete_deck(path, "announcements")
    assert {row["slug"]: row["notice_count"] for row in list_decks(path, include_latest=True)} == {
        "general": 62,
        "empty": 0,
    }


def test_add_deck_has_own_page_and_preserves_validation(publisher):
    client, token, _path = publisher
    index = client.get("/admin")
    assert 'href="/admin/new-deck"' in index.text and 'id="deck-name"' not in index.text
    form = client.get("/admin/new-deck")
    assert form.status_code == 200 and 'id="deck-name"' in form.text
    rejected = _create(client, token, "General", "Keep this input")
    assert rejected.status_code == 409
    assert 'id="deck-name"' in rejected.text and "Keep this input" in rejected.text
    assert _create(client, token, "Club Notes").headers["location"] == "/admin"
    assert "Club Notes" in client.get("/admin").text
    client.post("/logout", data={"csrf": token})
    assert client.get("/admin/new-deck").headers["location"] == "/login"
