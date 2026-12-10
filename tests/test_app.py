import re
import stat
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from noticedeck.app import create_app
from noticedeck.posts import relative_time
from noticedeck.security import COOKIE_NAME, verify_password
from noticedeck.settings import Settings

DEFAULT = "NoticeDeck"
REPLACEMENT = "NewPass123"
HTTPS = "https://noticedeck.test"


def csrf(response):
    found = re.search(r'name="csrf" value="([^"]+)"', response.text)
    assert found
    return found[1]


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app, base_url=HTTPS, follow_redirects=False) as test_client:
        yield test_client


def signin(client, password=DEFAULT, setup_code=""):
    current = client.get("/login")
    return client.post(
        "/login",
        data={
            "username": DEFAULT,
            "password": password,
            "setup_code": setup_code,
            "csrf": csrf(current),
        },
    )


def claim(client, tmp_path):
    code = (tmp_path / "setup-code.txt").read_text().strip()
    assert signin(client, setup_code=code).headers["Location"] == "/admin/password"
    current = client.get("/admin/password")
    return client.post(
        "/admin/password",
        data={"csrf": csrf(current), "password": REPLACEMENT, "confirmation": REPLACEMENT},
    )


@pytest.mark.parametrize(
    ("age", "value"),
    [(0, "0s ago"), (59, "59s ago"), (60, "1m ago"), (3600, "1h ago"), (86400, "1d ago")],
)
def test_relative_time_units(age, value):
    assert relative_time(100_000 - age, 100_000) == value


def test_public_requires_no_membership_and_defaults_are_guarded(client, tmp_path):
    response = client.get("/")
    assert response.status_code == 200
    assert "No updates yet" in response.text
    assert COOKIE_NAME not in response.cookies
    assert "object-src 'none'" in response.headers["content-security-policy"]
    missing = client.get("/posts/1")
    assert missing.status_code == 404
    assert "This notice is no longer available" in missing.text
    assert 'name="robots" content="noindex"' in missing.text
    assert COOKIE_NAME not in missing.cookies
    assert client.get("/admin").headers["Location"] == "/login"
    first = client.get("/login")
    header = first.headers["set-cookie"].lower()
    assert "secure" in header and "httponly" in header and "samesite=strict" in header
    assert first.headers["cache-control"] == "no-store"
    setup = tmp_path / "setup-code.txt"
    assert stat.S_IMODE(setup.stat().st_mode) == 0o600
    assert setup.read_text().strip() not in first.text
    assert signin(client).status_code == 401


def test_forced_change_revokes_setup_and_allows_publishing(client, tmp_path):
    setup = tmp_path / "setup-code.txt"
    code = setup.read_text().strip()
    assert signin(client, setup_code=code).headers["Location"] == "/admin/password"
    assert client.get("/admin").headers["Location"] == "/admin/password"
    current = client.get("/admin/password")
    first = csrf(current)
    assert (
        client.post("/admin/posts", data={"csrf": first, "title": "t", "body": "b"}).headers[
            "Location"
        ]
        == "/admin/password"
    )
    for bad in ("123456789", DEFAULT):
        response = client.post(
            "/admin/password",
            data={"csrf": first, "password": bad, "confirmation": bad},
        )
        assert response.status_code == 400
    assert (
        client.post(
            "/admin/password",
            data={"csrf": first, "password": REPLACEMENT, "confirmation": "x"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/admin/password",
            data={"csrf": "bad", "password": REPLACEMENT, "confirmation": REPLACEMENT},
        ).status_code
        == 403
    )
    replaced = client.post(
        "/admin/password",
        data={"csrf": first, "password": REPLACEMENT, "confirmation": REPLACEMENT},
    )
    assert replaced.headers["Location"] == "/admin"
    assert not setup.exists()

    current = client.get("/admin")
    token = csrf(current)
    assert first != token
    assert (
        client.post(
            "/admin/posts",
            data={"csrf": first, "title": "t", "body": "b"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/admin/posts",
            data={"csrf": token, "title": "a" * 141, "body": "b"},
        ).status_code
        == 400
    )
    for title, body, pin in (
        ("Pinned notice", "<script>alert('x')</script>", "true"),
        ("Newer unpinned", "Newer update", ""),
    ):
        posted = client.post(
            "/admin/posts",
            data={"csrf": token, "title": title, "body": body, "pinned": pin},
        )
        assert posted.headers["Location"] == "/admin"
    page = client.get("/").text
    assert page.index("Pinned notice") < page.index("Newer unpinned")
    assert "<script>alert" not in page
    assert "&lt;script&gt;" in page
    assert 'class="notice-body notice-excerpt">Newer update</p>' in page
    assert "Newer update" in client.get("/posts/2").text
    assert re.search(r'<time\b[^>]+datetime="[^"]+Z"', page)
    assert re.search(r"\b\d+s ago\b", page)
    pinned_page = client.get("/posts/1").text
    assert "Pinned notice" in pinned_page and "&lt;script&gt;" in pinned_page
    assert "<script>alert" not in pinned_page
    assert client.get("/posts/9223372036854775808").status_code == 404

    assert client.post("/logout", data={"csrf": token}).headers["Location"] == "/"
    assert signin(client, setup_code=code).status_code == 401
    assert signin(client, password=REPLACEMENT).headers["Location"] == "/admin"


def test_throttle_and_setup_code_survive_restart(tmp_path):
    config = Settings(data_dir=tmp_path)
    with TestClient(create_app(config), base_url=HTTPS, follow_redirects=False) as client:
        code = (tmp_path / "setup-code.txt").read_text()
        for _ in range(8):
            assert signin(client).status_code == 401
    with TestClient(create_app(config), base_url=HTTPS, follow_redirects=False) as client:
        assert (tmp_path / "setup-code.txt").read_text() == code
        response = signin(client, setup_code=code.strip())
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "300"


def test_admin_and_posts_survive_restart(tmp_path):
    config = Settings(data_dir=tmp_path)
    with TestClient(create_app(config), base_url=HTTPS, follow_redirects=False) as client:
        assert claim(client, tmp_path).headers["Location"] == "/admin"
        token = csrf(client.get("/admin"))
        assert (
            client.post(
                "/admin/posts",
                data={"csrf": token, "title": "Durable", "body": "Saved"},
            ).status_code
            == 303
        )
    with TestClient(create_app(config), base_url=HTTPS, follow_redirects=False) as client:
        assert signin(client, password=REPLACEMENT).headers["Location"] == "/admin"
        assert "Durable" in client.get("/").text
        assert not (tmp_path / "setup-code.txt").exists()


def test_password_is_stored_as_a_salted_hash(client):
    from noticedeck.security import get_admin

    password_hash = get_admin(client.app.state.db_path)["password_hash"]
    assert DEFAULT not in password_hash
    assert verify_password(DEFAULT, password_hash)


def test_alert_can_be_published_without_details(client, tmp_path):
    assert claim(client, tmp_path).headers["Location"] == "/admin"
    composer = client.get("/admin/decks/general")
    token = csrf(composer)
    assert "Alert text" in composer.text
    assert "More details (optional)" in composer.text
    assert (
        client.post(
            "/admin/posts", data={"csrf": token, "title": " ", "body": "Detail only"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/admin/posts", data={"csrf": token, "title": "Valid alert", "body": "a" * 4001}
        ).status_code
        == 400
    )
    published = client.post("/admin/posts", data={"csrf": token, "title": "Alert only"})
    assert published.headers["Location"] == "/admin"
    feed = client.get("/").text
    assert '<a href="/posts/1">Alert only</a>' in feed
    assert 'class="notice-body notice-excerpt"' not in feed
    detail = client.get("/posts/1").text
    assert "<h1>Alert only</h1>" in detail
    assert 'class="notice-body"' not in detail


def test_feed_only_shows_a_bounded_details_preview(client, tmp_path):
    assert claim(client, tmp_path).headers["Location"] == "/admin"
    token = csrf(client.get("/admin/decks/general"))
    body = "First line.\n\n" + "Additional details. " * 10 + "Only on the notice page."
    published = client.post(
        "/admin/posts", data={"csrf": token, "title": "Alert with details", "body": body}
    )
    assert published.status_code == 303
    feed = client.get("/").text
    excerpt = re.search(r'class="notice-body notice-excerpt">([^<]+)</p>', feed)
    assert excerpt
    assert excerpt[1].startswith("First line. Additional details.")
    assert len(excerpt[1]) <= 120
    assert excerpt[1].endswith("…")
    assert "Only on the notice page." not in feed
    assert body in client.get("/posts/1").text


@pytest.mark.parametrize(("kind", "extension"), [("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "webp")])
def test_installed_icons_and_push_icon_follow_admin_branding(client, tmp_path, kind, extension):
    assert claim(client, tmp_path).status_code == 303
    token = csrf(client.get("/admin/settings"))
    worker_url = "/pwa-icons/192.png"
    stock = client.get("/static/pwa-192.png").content
    assert client.get(worker_url).content == stock
    original = client.get("/manifest.webmanifest")
    assert original.headers["cache-control"] == "no-cache"
    assert [item["src"] for item in original.json()["icons"]] == [
        "/static/pwa-192.png", "/static/pwa-512.png",
    ]
    assert 'rel="apple-touch-icon" href="/static/pwa-192.png"' in client.get("/").text

    def upload(color):
        picture = BytesIO()
        Image.new("RGB", (160, 80), color).save(picture, format=kind)
        result = client.post(
            "/admin/settings",
            data={"csrf": token, "site_name": "Sample Board"},
            files={
                "site_logo": (f"board.{extension}", picture.getvalue(), f"image/{kind.lower()}")
            },
        )
        assert result.headers["location"] == "/admin/settings?saved=1"
        return client.get("/manifest.webmanifest").json()["icons"]

    first = upload("red")
    assert [item["src"].split("?")[0] for item in first] == [
        "/pwa-icons/192.png", "/pwa-icons/512.png",
    ]
    for size, item in zip((192, 512), first, strict=True):
        assert item["sizes"] == f"{size}x{size}" and item["type"] == "image/png"
        result = client.get(item["src"])
        assert result.headers["content-type"] == "image/png"
        image = Image.open(BytesIO(result.content))
        assert image.format == "PNG" and image.size == (size, size)
        assert image.getpixel((0, 0))[3] == 0  # The landscape logo is not cropped or stretched.
        assert image.getpixel((size // 2, size // 2))[0] > 200
    page = client.get("/").text
    apple = re.search(r'rel="apple-touch-icon" href="(/pwa-icons/180\.png\?v=[^"]+)"', page)
    assert apple and Image.open(BytesIO(client.get(apple[1]).content)).size == (180, 180)
    first_notification = client.get(worker_url)
    assert first_notification.headers["cache-control"] == "no-store"
    assert first_notification.content == client.get(first[0]["src"]).content != stock

    second = upload("blue")
    assert all(a["src"] != b["src"] for a, b in zip(first, second, strict=True))
    assert client.get(worker_url).content == client.get(second[0]["src"]).content
    assert client.get(worker_url).content != first_notification.content
    assert client.get("/pwa-icons/300.png").status_code == 404
    removed = client.post(
        "/admin/settings",
        data={"csrf": token, "site_name": "Sample Board", "remove_logo": "true"},
    )
    assert removed.headers["location"] == "/admin/settings?saved=1"
    assert client.get(worker_url).content == stock
    assert client.get("/manifest.webmanifest").json()["icons"] == original.json()["icons"]
    assert 'rel="apple-touch-icon" href="/static/pwa-192.png"' in client.get("/").text


def test_site_settings_update_name_and_icon_without_docker(tmp_path):
    config = Settings(data_dir=tmp_path, team_name="Configured fallback")
    png = BytesIO()
    Image.new("RGBA", (42, 42), (30, 70, 150, 255)).save(png, format="PNG")
    with TestClient(create_app(config), base_url=HTTPS, follow_redirects=False) as client:
        assert client.get("/admin/settings").headers["Location"] == "/login"
        assert client.post("/admin/settings", data={"site_name": "Untrusted"}).status_code == 303
        assert claim(client, tmp_path).headers["Location"] == "/admin"
        assert 'href="/admin/settings"' in client.get("/admin").text
        page = client.get("/admin/settings")
        assert "Site name" in page.text and "Site icon" in page.text
        for path, active in (
            ("/admin", "Decks"),
            ("/admin/notices", "Notices"),
            ("/admin/settings", "Site Settings"),
            ("/admin/push", "Push"),
        ):
            tab = client.get(path)
            assert 'aria-label="Admin sections"' in tab.text
            assert re.search(
                r'aria-current="page">\s*<svg.+?</svg>\s*<span>' + active + r"</span>",
                tab.text,
                re.DOTALL,
            )
            assert 'class="page-shell admin-shell' in tab.text
            assert all(
                f'href="{url}"' in tab.text
                for url in ("/admin", "/admin/notices", "/admin/settings", "/admin/push")
            )
        token = csrf(page)
        assert (
            client.post("/admin/settings", data={"csrf": "bad", "site_name": "Invalid"}).status_code
            == 403
        )
        assert (
            client.post(
                "/admin/settings",
                data={"csrf": token, "site_name": "Invalid"},
                files={"site_logo": ("fake.svg", b"<svg/>", "image/svg+xml")},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/admin/settings",
                data={"csrf": token, "site_name": "Invalid"},
                files={"site_logo": ("large.png", b"x" * (540 * 1024), "image/png")},
            ).status_code
            == 400
        )
        assert "Configured fallback" in client.get("/").text
        saved = client.post(
            "/admin/settings",
            data={"csrf": token, "site_name": "Riverside & Friends"},
            files={"site_logo": ("board.png", png.getvalue(), "image/png")},
        )
        assert saved.headers["Location"] == "/admin/settings?saved=1"
        home = client.get("/")
        assert "Riverside &amp; Friends" in home.text
        link = re.search(r'rel="icon" href="(/team-logo\?v=[0-9a-f]+)"', home.text)
        assert link and f'src="{link[1]}"' in home.text
        cached = client.get(link[1])
        assert cached.headers["content-type"] == "image/webp"
        assert Image.open(BytesIO(cached.content)).size == (42, 42)
        assert (
            client.post(
                "/admin/settings", data={"csrf": token, "site_name": "Riverside Board"}
            ).status_code
            == 303
        )
        assert client.get(link[1]).content == cached.content
    with TestClient(create_app(config), base_url=HTTPS, follow_redirects=False) as client:
        assert "Riverside Board" in client.get("/").text
        assert client.get(link[1]).content == cached.content
        assert signin(client, password=REPLACEMENT).status_code == 303
        token = csrf(client.get("/admin/settings"))
        assert (
            client.post(
                "/admin/settings",
                data={"csrf": token, "site_name": "Library", "remove_logo": "true"},
            ).status_code
            == 303
        )
        assert 'rel="icon" href="/static/icon.svg"' in client.get("/").text
        assert client.get("/team-logo").status_code == 404
