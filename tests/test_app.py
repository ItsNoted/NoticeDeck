import re
import stat

import pytest
from fastapi.testclient import TestClient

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
    assert client.get("/posts/1").status_code == 404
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
    assert "&lt;script&gt;" not in page
    assert "Newer update" not in page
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
    detail = client.get("/posts/1").text
    assert "<h1>Alert only</h1>" in detail
    assert 'class="notice-body"' not in detail
