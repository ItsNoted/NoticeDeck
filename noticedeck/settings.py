"""Application settings and environment loading."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Settings:
    data_dir: Path = Path("data")
    cookie_secure: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        secure = os.environ.get("NOTICEDECK_COOKIE_SECURE", "true").lower()
        if secure not in {"true", "false"}:
            raise ValueError("NOTICEDECK_COOKIE_SECURE must be true or false")
        return cls(
            data_dir=Path(os.environ.get("NOTICEDECK_DATA_DIR", "data")),
            cookie_secure=secure == "true",
        )
