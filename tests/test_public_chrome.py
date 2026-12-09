"""The public bell explains delivery status and the footer links to source."""

from fastapi.testclient import TestClient

from noticedeck.app import create_app
from noticedeck.posts import create_post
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
            assert "Choose which public decks can send alerts to this device." in page.text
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


def test_public_pages_do_not_advertise_admin(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path)), follow_redirects=False) as client:
        for path in ("/", "/notifications"):
            page = client.get(path)
            assert page.status_code == 200
            assert 'href="/admin' not in page.text
        assert client.get("/admin").headers["Location"] == "/login"
