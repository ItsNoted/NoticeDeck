"""Application settings and environment loading."""

import os
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .flyers import public_base_url

MAX_TEAM_NAME_LENGTH = 64
MAX_TEAM_LOGO_BYTES = 512 * 1024


@dataclass(frozen=True, slots=True)
class Settings:
    data_dir: Path = Path("data")
    cookie_secure: bool = True
    team_name: str = "NoticeDeck"
    team_logo_file: Path | None = None
    public_url: str | None = None

    def __post_init__(self) -> None:
        team_name = self.team_name.strip() or "NoticeDeck"
        if len(team_name) > MAX_TEAM_NAME_LENGTH or any(
            unicodedata.category(character) in {"Cc", "Cs"} for character in team_name
        ):
            raise ValueError("NOTICEDECK_TEAM_NAME must be at most 64 characters without controls")
        object.__setattr__(self, "team_name", team_name)
        if self.public_url is not None:
            try:
                object.__setattr__(self, "public_url", public_base_url(self.public_url))
            except ValueError as error:
                raise ValueError(f"NOTICEDECK_PUBLIC_URL is invalid: {error}") from error

    @classmethod
    def from_env(cls) -> "Settings":
        secure = os.environ.get("NOTICEDECK_COOKIE_SECURE", "true").lower()
        if secure not in {"true", "false"}:
            raise ValueError("NOTICEDECK_COOKIE_SECURE must be true or false")
        logo_file = os.environ.get("NOTICEDECK_TEAM_LOGO_FILE", "").strip()
        return cls(
            data_dir=Path(os.environ.get("NOTICEDECK_DATA_DIR", "data")),
            cookie_secure=secure == "true",
            team_name=os.environ.get("NOTICEDECK_TEAM_NAME", "NoticeDeck"),
            team_logo_file=Path(logo_file) if logo_file else None,
            public_url=os.environ.get("NOTICEDECK_PUBLIC_URL", "").strip() or None,
        )


def read_team_logo(path: Path) -> tuple[bytes, str]:
    """Load only the explicitly configured small raster file; no request-controlled paths."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_TEAM_LOGO_BYTES:
                raise ValueError("NOTICEDECK_TEAM_LOGO_FILE must be a raster file up to 512 KiB")
            data = stream.read(MAX_TEAM_LOGO_BYTES + 1)
    except OSError as error:
        raise ValueError("NOTICEDECK_TEAM_LOGO_FILE could not be read") from error

    if len(data) > MAX_TEAM_LOGO_BYTES:
        raise ValueError("NOTICEDECK_TEAM_LOGO_FILE exceeds 512 KiB")

    suffix = path.suffix.lower()
    if (
        suffix == ".png"
        and len(data) >= 45
        and data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
        and data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82")
    ):
        return data, "image/png"
    if (
        suffix in {".jpg", ".jpeg"}
        and data.startswith(b"\xff\xd8\xff")
        and data.endswith(b"\xff\xd9")
    ):
        return data, "image/jpeg"
    if (
        suffix == ".webp"
        and len(data) >= 21
        and data[:4] == b"RIFF"
        and int.from_bytes(data[4:8], "little") == len(data) - 8
        and data[8:16] in {b"WEBPVP8 ", b"WEBPVP8L", b"WEBPVP8X"}
    ):
        return data, "image/webp"
    raise ValueError(
        "NOTICEDECK_TEAM_LOGO_FILE must be PNG, JPEG, or WebP with a matching extension"
    )
