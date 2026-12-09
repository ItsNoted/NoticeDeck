"""Version stylesheet URLs so an upgrade cannot reuse an older stylesheet."""

from hashlib import sha256
from pathlib import Path


def stylesheet_urls(static_dir: Path) -> dict[str, str]:
    return {
        path.name: f"/static/{path.name}?v={sha256(path.read_bytes()).hexdigest()[:16]}"
        for path in sorted(static_dir.glob("*.css"))
    }
