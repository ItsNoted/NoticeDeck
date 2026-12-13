"""Access boundaries for optional deck password protection."""

import re

import pytest
from fastapi.testclient import TestClient

from noticedeck.app import create_app
from noticedeck.db import connection
from noticedeck.deck_security import DECK_WINDOW_LIMIT, unlock
from noticedeck.posts import (
    create_deck,
    create_post,
    create_post_for_delivery,
    get_deck_access,
    rename_deck,
)
from noticedeck.security import COOKIE_NAME, new_session
from noticedeck.settings import Settings

PASSWORD = "Shared password 123"
SECRET = "Protected notice title"
PRIVATE_LINK = "https://example.org/private-notice-details"
PRIVATE_LINK_LABEL = "Member pickup details"
ORIGIN = "https://noticedeck.test"


@pytest.fixture
def bench(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as admin:
        db = app.state.db_path
        session, token = new_session(db, "admin")
        admin.cookies.set(COOKIE_NAME, token)
        first = create_deck(db, "Members", "Private description")
        second = create_deck(db, "Staff")
        post, _ = create_post_for_delivery(
            db,
            SECRET,
            "Protected notice body",
            True,
            first,
            link_url=PRIVATE_LINK,
            link_label=PRIVATE_LINK_LABEL,
        )
        unrelated = create_post(db, "Unrelated", "Public notice body", False, second)
        with TestClient(app, base_url=ORIGIN, follow_redirects=False) as reader:
            yield admin, reader, session.csrf, db, post, unrelated


def protect(client, csrf, slug="members", **options):
    return client.post(
        f"/admin/decks/{slug}/protection",
        data={"csrf": csrf, "action": "set", "password": PASSWORD} | options,
    )


def csrf(response):
    match = re.search(r'name="csrf" value="([^"]+)"', response.text)
    assert match
    return match[1]


def unlock_form(client, slug="members", **options):
    token = csrf(client.get(f"/decks/{slug}"))
    return client.post(
        f"/decks/{slug}/unlock", data={"csrf": token, "password": PASSWORD} | options
    )


def test_protection_hides_notices_and_disables_rss_even_for_admin(bench):
    admin, reader, token, _, post, _ = bench
    assert SECRET in reader.get("/decks/members").text
    assert protect(admin, token).status_code == 303
    for url in ("/", "/decks/members", f"/posts/{post}", "/notifications"):
        result = reader.get(url)
        assert "Private description" not in result.text
        assert SECRET not in result.text
        assert PRIVATE_LINK not in result.text
        assert PRIVATE_LINK_LABEL not in result.text
        assert "Protected notice body" not in result.text
        assert result.headers["cache-control"] == "no-store"
    assert SECRET in admin.get(f"/posts/{post}").text
    for client in (reader, admin):
        result = client.get("/decks/members/rss.xml")
        assert result.status_code == 404
        assert result.headers["cache-control"] == "no-store"
    assert unlock_form(reader).status_code == 303
    assert 'class="notice-body notice-excerpt">Protected notice body</p>' in (
        reader.get("/decks/members").text
    )
    assert PRIVATE_LINK in reader.get(f"/posts/{post}").text
    assert PRIVATE_LINK_LABEL in reader.get(f"/posts/{post}").text
    assert reader.get("/decks/members/rss.xml").status_code == 404


def test_unlock_csrf_cookie_redirect_scope_expiry_and_rotation(bench):
    admin, reader, token, db, post, unrelated = bench
    assert protect(reader, "not-authenticated").status_code == 303
    assert protect(admin, "wrong-token").status_code == 403
    assert protect(admin, token, password="short").status_code == 400
    assert protect(admin, token).status_code == 303
    assert protect(admin, token, slug="staff").status_code == 303
    assert reader.post("/decks/members/unlock", data={"password": PASSWORD}).status_code == 403
    assert unlock_form(reader, password="Wrong password").status_code == 401
    result = unlock_form(reader, next_post_id=str(unrelated))
    assert result.headers["location"] == "/decks/members"
    cookie = result.headers["set-cookie"]
    assert all(flag in cookie for flag in ("HttpOnly", "Secure", "SameSite=strict"))
    assert SECRET in reader.get("/decks/members").text
    assert "Unrelated" not in reader.get("/decks/staff").text
    with connection(db) as conn:
        conn.execute("UPDATE deck_grants SET expires_at = 0")
    assert SECRET not in reader.get(f"/posts/{post}").text
    result = unlock_form(reader, next_post_id=str(post))
    assert result.headers["location"] == f"/posts/{post}"
    assert protect(admin, token, password="Replacement password 456").status_code == 303
    assert SECRET not in reader.get(f"/posts/{post}").text
    assert unlock_form(reader).status_code == 401
    with connection(db) as conn:
        assert conn.execute("SELECT count(*) FROM deck_grants").fetchone()[0] == 0
        stored = conn.execute("SELECT password_hash FROM decks WHERE slug='members'").fetchone()[0]
    assert "Replacement password" not in stored


def test_protection_survives_rename_and_blocks_disclosing_delete(bench):
    admin, reader, token, db, post, _ = bench
    assert protect(admin, token).status_code == 303
    assert unlock_form(reader).status_code == 303
    rename_deck(db, "members", "Members Hub")
    assert reader.get("/decks/members").headers["location"] == "/decks/members-hub"
    assert reader.get("/decks/members/rss.xml").status_code == 404
    assert SECRET in reader.get("/decks/members-hub").text
    delete = {"csrf": token, "confirm_delete": "yes"}
    assert admin.post("/admin/decks/members-hub/delete", data=delete).status_code == 400
    assert SECRET not in reader.get("/").text
    assert protect(admin, token, slug="members-hub", action="remove").status_code == 400
    assert (
        protect(admin, token, slug="members-hub", action="remove", confirm_public="yes").status_code
        == 303
    )
    assert admin.post("/admin/decks/members-hub/delete", data=delete).status_code == 303
    assert SECRET in reader.get("/").text
    assert SECRET in reader.get(f"/posts/{post}").text


def test_default_root_deck_is_protected_even_if_renamed(bench):
    admin, reader, token, db, _, _ = bench
    create_post(db, SECRET, "Default body", False)
    assert protect(admin, token, slug="general").status_code == 303
    rename_deck(db, "general", "Default Name")
    assert SECRET not in reader.get("/").text
    assert reader.get("/rss.xml").status_code == 404
    assert reader.get("/decks/default-name/rss.xml").status_code == 404
    result = unlock_form(reader, slug="default-name")
    assert result.headers["location"] == "/"
    assert SECRET in reader.get("/").text


def test_unlock_limit_is_shared_across_sources(bench, monkeypatch):
    admin, reader, token, db, *_ = bench
    assert protect(admin, token).status_code == 303
    deck, version = get_deck_access(db, "members")
    monkeypatch.setattr("noticedeck.deck_security.verify_password", lambda *args: False)
    for i in range(DECK_WINDOW_LIMIT):
        assert unlock(db, deck["id"], version, f"source-{i}", "Wrong") == (401, None)
    result = unlock_form(reader)
    assert result.status_code == 429
    assert result.headers["retry-after"] == "300"
