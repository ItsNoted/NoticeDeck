from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from noticedeck.app import create_app
from noticedeck.deck_security import change_protection
from noticedeck.flyers import DPI, LETTER, public_base_url, render_flyer
from noticedeck.posts import create_deck, create_post, get_deck, rename_deck
from noticedeck.security import COOKIE_NAME, new_session
from noticedeck.settings import Settings


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "//notices.test",
        "https://user:pass@notices.test",
        "https://notices.test/?token=value",
        "https://notices.test/#secret",
        "https://notices.test/../another",
        "https://notices.test/sub%2fpath",
        "https://notices.test:invalid",
        "http://[::1]extra",
        "https://notices.test:0",
        "https://notices.test:",
        "https://-notices.test",
        "https://notices.test\n",
    ],
)
def test_public_url_rejects_unsafe_or_ambiguous_addresses(url):
    with pytest.raises(ValueError):
        public_base_url(url)


def test_public_url_preserves_supported_host_port_and_mount():
    assert public_base_url("http://[::1]:8080/notices/") == "http://[::1]:8080/notices"
    assert public_base_url("https://éxample.test") == "https://xn--xample-9ua.test"
    assert public_base_url("https://NOTICES.test/") == "https://notices.test"


def test_pdf_and_png_are_print_ready():
    args = {
        "name": "Opening hours – Café",
        "url": "https://example.org/decks/cafe",
        "protected": True,
    }
    data = render_flyer(**args, file_type="png")
    with Image.open(BytesIO(data)) as image:
        assert image.size == LETTER
        assert image.getpixel((0, 0)) == (255, 255, 255)
        assert image.info["dpi"][0] == pytest.approx(DPI, abs=0.1)
    pdf = render_flyer(**args, file_type="pdf")
    assert pdf.startswith(b"%PDF-")
    assert b"/MediaBox [ 0 0 612.0 792.0 ]" in pdf
    assert pdf.rstrip().endswith(b"%%EOF")


def test_admin_flyer_uses_configured_public_base_and_canonical_deck(tmp_path, monkeypatch):
    app = create_app(Settings(data_dir=tmp_path, public_url="https://notices.example/updates/"))
    with TestClient(app, base_url="https://dashboard.test", follow_redirects=False) as client:
        path = app.state.db_path
        slug = create_deck(path, "Staff Only")
        deck = get_deck(path, slug)
        create_post(path, "Do not include", "Internal test notice", False, slug)
        assert change_protection(path, deck["id"], "Never put this in QR")
        new_slug = rename_deck(path, slug, "Staff Notices")
        original_route = f"/admin/decks/{slug}/flyer.pdf"
        assert client.get(original_route).headers["location"] == "/login"
        _, setup_token = new_session(path, "setup")
        client.cookies.set(COOKIE_NAME, setup_token)
        assert client.get(original_route).headers["location"] == "/admin/password"
        _, admin_token = new_session(path, "admin")
        client.cookies.set(COOKIE_NAME, admin_token)

        captured = {}

        def spy(**fields):
            captured.update(fields)
            return b"fake bytes"

        monkeypatch.setattr("noticedeck.routes.admin.render_flyer", spy)
        pdf = client.get(original_route, headers={"x-forwarded-host": "unverified.example"})
        assert pdf.status_code == 200
        assert pdf.headers["content-type"] == "application/pdf"
        assert pdf.headers["cache-control"] == "no-store"
        assert (
            pdf.headers["content-disposition"]
            == f'attachment; filename="noticedeck-{new_slug}-flyer.pdf"'
        )
        assert captured == {
            "name": "Staff Notices",
            "protected": True,
            "url": "https://notices.example/updates/decks/staff-notices",
            "file_type": "pdf",
        }
        png = client.get("/admin/decks/general/flyer.png")
        assert png.headers["content-type"] == "image/png"
        assert captured["url"] == "https://notices.example/updates/"
        assert client.get("/admin/decks/general/flyer.svg").status_code == 404
        assert client.get("/admin/decks/missing/flyer.pdf").status_code == 404


def test_admin_flyer_url_falls_back_to_authenticated_browser_url(tmp_path, monkeypatch):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(
        app, base_url="https://dashboard.test:1234/bulletin/", root_path="/bulletin"
    ) as client:
        _, token = new_session(app.state.db_path, "admin")
        client.cookies.set(COOKIE_NAME, token)
        captured = {}

        def spy(**fields):
            captured.update(fields)
            return b"test"

        monkeypatch.setattr("noticedeck.routes.admin.render_flyer", spy)
        assert (
            client.get(
                "admin/decks/general/flyer.png", headers={"x-forwarded-host": "not-used.test"}
            ).status_code
            == 200
        )
        assert captured["url"] == "https://dashboard.test:1234/bulletin/"
