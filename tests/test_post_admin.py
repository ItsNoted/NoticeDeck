import re
import sqlite3

import pytest
from fastapi.testclient import TestClient

from noticedeck.app import create_app
from noticedeck.db import connection, prepare_database
from noticedeck.posts import create_post, get_deck, get_post, list_posts, update_deck_post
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


def test_publish_and_edit_replace_only_the_pin_in_the_same_deck(publisher):
    client, csrf, path = publisher
    assert client.post("/admin/decks", data={"csrf": csrf, "name": "Club"}).status_code == 303
    club = create_post(path, "Club pin", "", True, "club")
    first = create_post(path, "Original pin", "Still readable", True)
    assert _publish(client, csrf, "general", "Published as pinned", "true").status_code == 303
    top, older = list_posts(path)
    assert top["pinned"] and older["id"] == first and not older["pinned"]
    assert "Still readable" in client.get(f"/posts/{first}").text
    assert client.get("/").text.count("notice-pinned") == 1
    assert get_post(path, club)["pinned"]

    edit = f"/admin/decks/general/posts/{first}/edit"
    assert "Pinning this replaces the current pin." in client.get(edit).text
    fields = {"csrf": csrf, "title": "Original pin", "body": "Still readable"}
    assert client.post(edit, data=fields | {"pinned": "true"}).status_code == 303
    assert [post["id"] for post in list_posts(path) if post["pinned"]] == [first]
    # An unseen or out-of-deck target cannot remove the current pin.
    assert not update_deck_post(path, 1, club, "Wrong deck", "", True)
    assert get_post(path, first)["pinned"] and get_post(path, club)["pinned"]
    assert client.post(edit, data=fields).status_code == 303
    assert not any(post["pinned"] for post in list_posts(path))


def test_legacy_multiple_pins_keep_the_first_feed_pin_without_deleting_posts(publisher):
    client, _, path = publisher
    older = create_post(path, "Older", "Keep this body", False)
    newer = create_post(path, "Newer", "Keep this too", False)
    last = create_post(path, "Latest", "", False)
    with connection(path) as db:
        db.execute("DROP INDEX posts_one_pin_per_deck")
        db.execute("UPDATE posts SET pinned = 1, created_at = 10")
        db.execute("UPDATE posts SET created_at = 9 WHERE id = ?", (last,))
    for _ in range(2):
        prepare_database(path.parent)
        assert [post["id"] for post in list_posts(path) if post["pinned"]] == [newer]
        assert len(list_posts(path)) == 3
        assert "Keep this body" in client.get(f"/posts/{older}").text
    with pytest.raises(sqlite3.IntegrityError), connection(path) as db:
        db.execute("UPDATE posts SET pinned = 1 WHERE id = ?", (older,))


def test_edit_and_delete_published_notice(publisher):
    client, csrf, path = publisher
    _publish(client, csrf, "general", "Original alert", pinned="true")
    original = list_posts(path)[0]
    post_id = original["id"]
    base = f"/admin/decks/general/posts/{post_id}"
    form = client.get(base + "/edit")
    assert form.status_code == 200
    assert 'value="Original alert"' in form.text and ">Test body</textarea>" in form.text
    assert 'value="true" checked' in form.text
    dashboard = client.get("/admin")
    assert f'href="{base}/edit"' not in dashboard.text
    assert "Published in General" not in dashboard.text
    category_index = client.get("/admin/notices")
    assert 'aria-label="Notice categories"' in category_index.text
    assert 'href="/admin/notices/general"' in category_index.text
    assert "1 notice" in category_index.text and "Original alert" not in category_index.text
    assert "New notice" not in category_index.text
    notice_tab = client.get("/admin/notices/general")
    assert f'href="{base}/edit"' in notice_tab.text
    assert "Published in General" in notice_tab.text
    assert re.search(
        r'aria-current="page">\s*<svg.+?</svg>\s*<span>Notices</span>', notice_tab.text, re.DOTALL
    )
    assert re.search(
        r'aria-current="page">\s*<svg.+?</svg>\s*<span>Notices</span>', form.text, re.DOTALL
    )
    composer = client.get("/admin/decks/general")
    assert 'id="published"' not in composer.text
    assert f'href="{base}/edit"' not in composer.text
    assert client.post(base + "/edit", data={"csrf": "bad", "title": "Edit"}).status_code == 403
    assert client.post(base + "/edit", data={"csrf": csrf, "title": " "}).status_code == 400
    saved = client.post(base + "/edit", data={"csrf": csrf, "title": "Updated", "body": ""})
    assert saved.status_code == 303
    assert saved.headers["location"] == "/admin/notices/general"
    updated = get_post(path, post_id)
    assert updated["created_at"] == original["created_at"]
    assert updated["deck_id"] == original["deck_id"]
    assert not updated["pinned"] and updated["body"] == ""
    assert "Updated" in client.get(f"/posts/{post_id}").text
    assert client.post(base + "/delete", data={"csrf": csrf}).status_code == 400
    assert (
        client.post(base + "/delete", data={"csrf": "bad", "confirm_delete": "yes"}).status_code
        == 403
    )
    deleted = client.post(base + "/delete", data={"csrf": csrf, "confirm_delete": "yes"})
    assert deleted.status_code == 303
    assert deleted.headers["location"] == "/admin/notices/general"
    with TestClient(client.app, base_url=ORIGIN) as reader:
        unavailable = reader.get(f"/posts/{post_id}")
        assert unavailable.status_code == 404
        assert unavailable.headers["content-type"].startswith("text/html")
        assert unavailable.headers["cache-control"] == "no-store"
        assert (
            '<h1 id="unavailable-title">This notice is no longer available</h1>' in unavailable.text
        )
        assert 'href="/" class="primary-button"' in unavailable.text
        assert "Original alert" not in unavailable.text and "Test body" not in unavailable.text
        assert reader.get("/").status_code == 200
    _publish(client, csrf, "general", "Different notice")
    assert list_posts(path)[0]["id"] > post_id
    assert client.get(base + "/edit").status_code == 404
    assert (
        client.post(base + "/delete", data={"csrf": csrf, "confirm_delete": "yes"}).status_code
        == 404
    )


def test_post_management_respects_admin_and_deck_scope(publisher):
    client, csrf, path = publisher
    _create(client, csrf, "Film Club")
    _publish(client, csrf, "general", "Other deck notice")
    post_id = list_posts(path)[0]["id"]
    wrong = f"/admin/decks/film-club/posts/{post_id}"
    assert client.get(wrong + "/edit").status_code == 404
    assert client.post(wrong + "/edit", data={"csrf": csrf, "title": "No"}).status_code == 404
    assert (
        client.post(wrong + "/delete", data={"csrf": csrf, "confirm_delete": "yes"}).status_code
        == 404
    )
    _publish(client, csrf, "film-club", "Archived notice")
    film_post = list_posts(path, get_deck(path, "film-club")["id"])[0]
    assert (
        client.post(
            "/admin/decks/film-club/delete", data={"csrf": csrf, "confirm_delete": "yes"}
        ).status_code
        == 303
    )
    assert client.get(f"/admin/decks/film-club/posts/{film_post['id']}/edit").status_code == 404
    assert get_post(path, film_post["id"])["deck_slug"] == "general"
    assert client.post("/logout", data={"csrf": csrf}).status_code == 303
    assert client.get(f"/admin/decks/general/posts/{post_id}/edit").headers["location"] == "/login"


def test_manage_notice_older_than_first_page(publisher):
    client, _csrf, path = publisher
    first = create_post(path, "Old notice", "", False)
    for i in range(50):
        create_post(path, f"Recent notice {i}", "", False)
    assert "Older notices" in client.get("/admin/notices/general").text
    page = client.get("/admin/notices/general?page=2")
    assert "Newer notices" in page.text
    assert f"/admin/decks/general/posts/{first}/edit" in page.text


def test_notices_tab_switches_decks_without_showing_other_notice_history(publisher):
    client, csrf, path = publisher
    _create(client, csrf, "Film Club")
    _publish(client, csrf, "general", "Older General")
    _publish(client, csrf, "general", "Latest General")
    _publish(client, csrf, "film-club", "Film announcement")
    film = list_posts(path, get_deck(path, "film-club")["id"])[0]
    page = client.get("/admin/notices/film-club")
    assert 'href="/admin/notices/film-club"' in client.get("/admin/notices").text
    assert 'href="/admin/notices">← All notice categories' in page.text
    assert "New notice for Film Club" in page.text
    assert client.get("/admin/notices?deck=film-club&page=2").headers["location"] == (
        "/admin/notices/film-club?page=2"
    )
    assert "Published in Film Club" in page.text
    assert f"/admin/decks/film-club/posts/{film['id']}/edit" in page.text
    assert "Older General" not in page.text
    assert client.get("/admin?deck=film-club&page=2").headers["location"] == (
        "/admin/notices/film-club?page=2"
    )
    assert client.get("/admin/notices/unknown").status_code == 404
    assert client.post("/logout", data={"csrf": csrf}).status_code == 303
    assert client.get("/admin/notices/film-club").headers["location"] == "/login"
    assert client.get("/admin/notices").headers["location"] == "/login"


def test_publish_edit_and_remove_notice_link(publisher):
    client, csrf, path = publisher
    url = "https://example.org/form?team=a&day=6#signup"
    assert (
        client.post(
            "/admin/posts", data={"csrf": csrf, "title": "Sign up", "link_url": url}
        ).status_code
        == 303
    )
    notice = list_posts(path)[0]
    post_id = notice["id"]
    assert notice["link_url"] == url
    for public in ("/", f"/posts/{post_id}"):
        assert 'href="https://example.org/form?team=a&amp;day=6#signup"' in client.get(public).text
        assert ">Open link</a>" in client.get(public).text
    edit = f"/admin/decks/general/posts/{post_id}/edit"
    assert 'value="https://example.org/form?team=a&amp;day=6#signup"' in client.get(edit).text
    assert (
        client.post(
            edit, data={"csrf": csrf, "title": "Sign up", "link_url": "http://example.org/other"}
        ).status_code
        == 303
    )
    assert 'href="http://example.org/other"' in client.get(f"/posts/{post_id}").text
    assert (
        client.post(edit, data={"csrf": csrf, "title": "Sign up", "link_url": ""}).status_code
        == 303
    )
    assert "Open link" not in client.get(f"/posts/{post_id}").text


def test_notice_link_label_can_be_set_edited_and_cleared(publisher):
    client, csrf, path = publisher
    url = "https://example.org/practice"
    fields = {"csrf": csrf, "title": "Friday practice", "link_url": url}
    compose = client.get("/admin/decks/general").text
    assert 'name="link_label"' in compose
    assert (
        client.post(
            "/admin/posts", data=fields | {"link_label": "  Practice   schedule  "}
        ).status_code
        == 303
    )
    notice = list_posts(path)[0]
    post_id = notice["id"]
    assert notice["link_label"] == "Practice schedule"
    public = f"/posts/{post_id}"
    edit = f"/admin/decks/general/posts/{post_id}/edit"
    for page in ("/", "/decks/general", public):
        assert f'<a href="{url}" rel="noreferrer">Practice schedule</a>' in client.get(page).text
    assert 'value="Practice schedule"' in client.get(edit).text
    assert client.post(edit, data=fields | {"link_label": "Times & <locations>"}).status_code == 303
    assert ">Times &amp; &lt;locations&gt;</a>" in client.get(public).text
    assert "Times & <locations>" not in client.get(public).text
    assert client.post(edit, data=fields | {"link_label": " "}).status_code == 303
    assert ">Open link</a>" in client.get(public).text
    assert (
        client.post(
            edit, data=fields | {"link_url": "", "link_label": "Practice schedule"}
        ).status_code
        == 303
    )
    assert "notice-link" not in client.get(public).text
    assert get_post(path, post_id)["link_label"] == ""


def test_overlong_notice_link_label_preserves_form_and_database(publisher):
    client, csrf, path = publisher
    fields = {
        "csrf": csrf,
        "title": "Friday practice",
        "link_url": "https://example.org/practice",
        "link_label": "x" * 81,
    }
    post_id = create_post(path, "Existing notice", "", False)
    for url in ("/admin/posts", f"/admin/decks/general/posts/{post_id}/edit"):
        rejected = client.post(url, data=fields)
        assert rejected.status_code == 400
        assert "Use 80 characters or fewer for the link label." in rejected.text
        assert f'value="{fields["link_label"]}"' in rejected.text
    assert [notice["title"] for notice in list_posts(path)] == ["Existing notice"]


def test_upgrade_preserves_links_on_existing_notices(publisher):
    client, csrf, path = publisher
    url = "https://example.org/practice"
    client.post("/admin/posts", data={"csrf": csrf, "title": "Legacy link", "link_url": url})
    post_id = list_posts(path)[0]["id"]
    with connection(path) as db:
        db.execute("ALTER TABLE posts DROP COLUMN link_label")
    for _ in range(2):
        assert prepare_database(path.parent) == path
        assert get_post(path, post_id)["link_label"] == ""
        assert (
            f'<a href="{url}" rel="noreferrer">Open link</a>'
            in client.get(f"/posts/{post_id}").text
        )


@pytest.mark.parametrize(
    "url",
    ["javascript:alert(1)", "//example.org", "https://", "https://user@example.org", "/relative"],
)
def test_reject_invalid_notice_links(publisher, url):
    client, csrf, path = publisher
    rejected = client.post("/admin/posts", data={"csrf": csrf, "title": "Alert", "link_url": url})
    assert rejected.status_code == 400 and "Enter a full link" in rejected.text
    assert list_posts(path) == []
    post_id = create_post(path, "Existing", "", False)
    rejected = client.post(
        f"/admin/decks/general/posts/{post_id}/edit",
        data={"csrf": csrf, "title": "Alert", "link_url": url},
    )
    assert rejected.status_code == 400
    assert get_post(path, post_id)["title"] == "Existing"
