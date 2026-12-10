"""Team branding is optional, bounded, and served only from the app origin."""

from base64 import b64decode
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from noticedeck.app import create_app
from noticedeck.settings import MAX_TEAM_LOGO_BYTES, Settings

PNG = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
)


def test_default_header_and_no_logo_endpoint(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        page = client.get("/")
        assert 'class="brand-name">NoticeDeck<' in page.text
        assert 'class="brand-mark"' in page.text
        assert 'rel="icon" href="/static/icon.svg"' in page.text
        assert "Powered by NoticeDeck" in page.text
        assert client.get("/team-logo").status_code == 404


def test_public_branding_uses_only_the_configured_logo(tmp_path):
    logo = tmp_path / "logo.png"
    logo.write_bytes(PNG)
    other_file = tmp_path / "unrelated.png"
    other_file.write_bytes(b"never exposed")
    settings = Settings(
        data_dir=tmp_path / "data",
        team_name="  Riverside & <Friends>  ",
        team_logo_file=logo,
    )
    with TestClient(create_app(settings)) as client:
        page = client.get("/")
        assert "Riverside &amp; &lt;Friends&gt;" in page.text
        assert "<Friends>" not in page.text
        assert 'src="/team-logo"' in page.text
        assert 'rel="icon" href="/team-logo"' in page.text
        assert 'rel="icon" href="/static/icon.svg"' not in page.text
        assert "Powered by NoticeDeck" in page.text
        response = client.get("/team-logo", params={"path": str(other_file)})
        assert response.content == PNG
        assert response.headers["content-type"] == "image/png"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "img-src 'self'" in page.headers["content-security-policy"]
        assert client.get("/team-logo/unrelated.png").status_code == 404
        manifest = client.get("/manifest.webmanifest").json()
        for size, item in zip((192, 512), manifest["icons"], strict=True):
            assert item["src"].startswith(f"/pwa-icons/{size}.png?v=1-")
            result = client.get(item["src"])
            assert Image.open(BytesIO(result.content)).size == (size, size)
        assert client.get("/pwa-icons/192.png").content == client.get(
            manifest["icons"][0]["src"]
        ).content


def test_configured_pwa_icon_handles_extreme_aspect_ratio(tmp_path):
    logo = tmp_path / "stripe.png"
    Image.new("RGBA", (1024, 1), (230, 20, 30, 255)).save(logo)
    settings = Settings(data_dir=tmp_path / "data", team_logo_file=logo)
    with TestClient(create_app(settings)) as client:
        manifest = client.get("/manifest.webmanifest").json()
        result = client.get(manifest["icons"][0]["src"])
        image = Image.open(BytesIO(result.content))
        assert image.size == (192, 192)
        assert image.getpixel((96, 95)) == (230, 20, 30, 255)
        assert image.getpixel((96, 40))[3] == 0


def test_reads_and_validates_branding_environment(monkeypatch, tmp_path):
    logo = tmp_path / "logo.webp"
    monkeypatch.setenv("NOTICEDECK_TEAM_NAME", "North Street Club")
    monkeypatch.setenv("NOTICEDECK_TEAM_LOGO_FILE", str(logo))
    settings = Settings.from_env()
    assert settings.team_name == "North Street Club"
    assert settings.team_logo_file == logo
    with pytest.raises(ValueError, match="NOTICEDECK_TEAM_NAME"):
        Settings(team_name="x" * 65)
    with pytest.raises(ValueError, match="NOTICEDECK_TEAM_NAME"):
        Settings(team_name="Riverside\nFriends")


@pytest.mark.parametrize(
    ("filename", "contents"),
    [
        ("fake.png", b"<svg/>"),
        ("renamed.svg", PNG),
        ("oversized.png", b"x" * (MAX_TEAM_LOGO_BYTES + 1)),
    ],
)
def test_bad_logo_blocks_startup(tmp_path, filename, contents):
    logo = tmp_path / filename
    logo.write_bytes(contents)
    with (
        pytest.raises(ValueError, match="NOTICEDECK_TEAM_LOGO_FILE"),
        TestClient(create_app(Settings(data_dir=tmp_path / "data", team_logo_file=logo))),
    ):
        pytest.fail("Misconfigured logos must not be served")
