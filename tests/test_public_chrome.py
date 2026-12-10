"""The public bell explains delivery status and the footer links to source."""

from fastapi.testclient import TestClient

from noticedeck.app import create_app
from noticedeck.posts import create_deck, create_post
from noticedeck.settings import Settings


def test_public_chrome_on_feed_and_notice(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, team_name="Test team"))
    with TestClient(app) as client:
        post = create_post(app.state.db_path, "Sample notice", "Test body", False)
        for path in ("/", f"/posts/{post}"):
            page = client.get(path)
            assert page.status_code == 200
            assert 'aria-label="Phone alerts"' in page.text
            assert "visit-marker" not in page.text
            assert "data-visit-" not in page.text
            assert 'data-push-preferences' in page.text
            assert "Save notifications" in page.text
            assert "Phone alert setup help" in page.text
            assert 'src="/static/push.js?v=' in page.text
            assert 'href="/notifications"' in page.text
            assert "Test team" in page.text
            assert "For demonstration only." not in page.text
            assert 'href="https://github.com/ItsNoted/NoticeDeck"' in page.text
            assert 'aria-label="NoticeDeck on GitHub"' in page.text
        assert 'aria-label="Phone alerts"' not in client.get("/login").text

        guide = client.get("/notifications")
        assert guide.status_code == 200
        assert "Add to Home Screen" in guide.text
        assert "On Android" in guide.text
        assert "Checking whether phone alerts are available." in guide.text
        assert "data-push-preferences" in guide.text


def test_scroll_cue_is_available_only_for_feeds_with_multiple_decks(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        app = client.app
        post = create_post(app.state.db_path, "Sample notice", "", False)
        assert "deck-scroll-cue" not in client.get("/").text
        create_deck(app.state.db_path, "Club updates")
        for path, active in (("/", "/"), ("/decks/club-updates", "/decks/club-updates")):
            page = client.get(path).text
            assert 'id="deck-feed-tabs" aria-label="Decks"' in page
            assert f'href="{active}" aria-current="page"' in page
            assert 'aria-controls="deck-feed-tabs" aria-label="Show more decks" hidden' in page
            for kind, name in (("css_urls", "deck-scroll-cue.css"),
                               ("script_urls", "deck-scroll-cue.js")):
                url = app.state.templates.env.globals[kind][name]
                assert "?v=" in url and url in page and client.get(url).is_success
        assert "deck-scroll-cue" not in client.get(f"/posts/{post}").text


def test_public_pages_do_not_advertise_admin(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path)), follow_redirects=False) as client:
        for path in ("/", "/notifications"):
            page = client.get(path)
            assert page.status_code == 200
            assert 'href="/admin' not in page.text
        assert client.get("/admin").headers["Location"] == "/login"


def test_stylesheet_urls_track_packaged_content(tmp_path):
    from hashlib import sha256

    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        page = client.get("/").text
        asset = client.get("/static/site.css")
        version = sha256(asset.content).hexdigest()[:16]
        assert asset.status_code == 200
        assert f'href="/static/site.css?v={version}"' in page
        assert client.get(f"/static/site.css?v={version}").content == asset.content
        assert "admin-shell.css" not in page

        admin_asset = client.get("/static/admin-shell.css")
        admin_version = sha256(admin_asset.content).hexdigest()[:16]
        assert app.state.templates.env.globals["css_urls"]["admin-shell.css"] == (
            f"/static/admin-shell.css?v={admin_version}"
        )
        assert ".notice-categories" in admin_asset.text
        assert "white-space: nowrap" in admin_asset.text
