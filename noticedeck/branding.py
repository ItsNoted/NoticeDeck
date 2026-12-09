"""Persistent publisher-managed site branding."""

import hashlib
from io import BytesIO
from pathlib import Path

from PIL import Image

from .db import connection
from .settings import MAX_TEAM_LOGO_BYTES, Settings

MAX_LOGO_SIDE = 1024
SUPPORTED_FORMATS = ("PNG", "JPEG", "WEBP")


def safe_uploaded_logo(data: bytes) -> bytes:
    if not 0 < len(data) <= MAX_TEAM_LOGO_BYTES:
        raise ValueError("Choose an image no larger than 512 KiB.")
    try:
        with Image.open(BytesIO(data), formats=SUPPORTED_FORMATS) as image:
            if max(image.size) > MAX_LOGO_SIDE or getattr(image, "is_animated", False):
                raise ValueError("Choose a still image no larger than 1024 × 1024 pixels.")
            image.load()
            clean = Image.new("RGBA", image.size)
            clean.paste(image.convert("RGBA"))
            output = BytesIO()
            clean.save(output, format="WEBP", quality=88, method=3)
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("Choose a valid PNG, JPEG, or WebP image.") from error
    result = output.getvalue()
    if len(result) > MAX_TEAM_LOGO_BYTES:
        raise ValueError("Choose a smaller or simpler image.")
    return result


def branding_context(path: Path, settings: Settings, fallback_logo: bool) -> tuple[str, str | None]:
    with connection(path) as db:
        row = db.execute(
            "SELECT name, logo_mode, logo_hash FROM site_branding WHERE id=1"
        ).fetchone()
    if row is None:
        return settings.team_name, "/team-logo" if fallback_logo else None
    if row["logo_mode"] == "custom":
        return row["name"], "/team-logo?v=" + row["logo_hash"]
    return row["name"], "/team-logo" if row["logo_mode"] == "inherit" and fallback_logo else None


def site_logo(path: Path, fallback: tuple[bytes, str] | None) -> tuple[bytes, str] | None:
    with connection(path) as db:
        row = db.execute("SELECT logo_mode, logo FROM site_branding WHERE id=1").fetchone()
    if row is None or row["logo_mode"] == "inherit":
        return fallback
    return (row["logo"], "image/webp") if row["logo_mode"] == "custom" else None


def save_branding(path: Path, name: str, logo: bytes | None, *, remove: bool = False) -> None:
    with connection(path) as db:
        if logo is not None or remove:
            mode = "custom" if logo is not None else "none"
            digest = hashlib.sha256(logo).hexdigest()[:16] if logo is not None else None
            db.execute(
                """INSERT INTO site_branding (id, name, logo_mode, logo_hash, logo)
                   VALUES (1, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET
                   name=excluded.name, logo_mode=excluded.logo_mode,
                   logo_hash=excluded.logo_hash, logo=excluded.logo""",
                (name, mode, digest, logo),
            )
        else:
            db.execute(
                """INSERT INTO site_branding (id, name) VALUES (1, ?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name""",
                (name,),
            )
