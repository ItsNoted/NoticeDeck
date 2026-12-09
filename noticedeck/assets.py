"""Version asset URLs so an upgrade cannot reuse stale browser assets."""

from hashlib import sha256
from pathlib import Path


def versioned_urls(static_dir: Path, pattern: str) -> dict[str, str]:
    return {
        path.name: f"/static/{path.name}?v={sha256(path.read_bytes()).hexdigest()[:16]}"
        for path in sorted(static_dir.glob(pattern))
    }


def stylesheet_urls(static_dir: Path) -> dict[str, str]:
    return versioned_urls(static_dir, "*.css")
