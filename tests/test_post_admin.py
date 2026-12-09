import re

import pytest
from fastapi.testclient import TestClient

from noticedeck.app import create_app
from noticedeck.posts import create_post, get_deck, get_post, list_posts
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
    assert f'href="{base}/edit"' in client.get("/admin/decks/general").text
    assert client.post(base + "/edit", data={"csrf": "bad", "title": "Edit"}).status_code == 403
    assert client.post(base + "/edit", data={"csrf": csrf, "title": " "}).status_code == 400
    assert (
        client.post(base + "/edit", data={"csrf": csrf, "title": "Updated", "body": ""}).status_code
        == 303
    )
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
    assert (
        client.post(base + "/delete", data={"csrf": csrf, "confirm_delete": "yes"}).status_code
        == 303
    )
    assert client.get(f"/posts/{post_id}").status_code == 404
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
    assert "Older notices" in client.get("/admin/decks/general").text
    page = client.get("/admin/decks/general?page=2")
    assert "Newer notices" in page.text
    assert f"/admin/decks/general/posts/{first}/edit" in page.text
