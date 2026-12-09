"""Public notice queries, persistence, and presentation helpers."""

import time
from datetime import UTC, datetime
from pathlib import Path

from .db import connection


def relative_time(timestamp: int, now: int | None = None) -> str:
    age = max(0, (int(time.time()) if now is None else now) - timestamp)
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m"), (1, "s")):
        if age >= size:
            return f"{age // size}{unit} ago"
    return "0s ago"


def _post(row, now: int) -> dict:
    timestamp = row["created_at"]
    return {
        "id": row["id"],
        "title": row["title"],
        "body": row["body"],
        "pinned": bool(row["pinned"]),
        "created_at": datetime.fromtimestamp(timestamp, UTC).isoformat().replace("+00:00", "Z"),
        "relative_time": relative_time(timestamp, now),
    }


def list_posts(path: Path) -> list[dict]:
    with connection(path) as db:
        rows = db.execute(
            "SELECT * FROM posts ORDER BY pinned DESC, created_at DESC, id DESC LIMIT 50"
        ).fetchall()
    now = int(time.time())
    return [_post(row, now) for row in rows]


def get_post(path: Path, post_id: int) -> dict | None:
    if not 0 < post_id <= 2**63 - 1:
        return None
    with connection(path) as db:
        row = db.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    return _post(row, int(time.time())) if row else None


def create_post(path: Path, title: str, body: str, pinned: bool) -> int:
    with connection(path) as db:
        result = db.execute(
            "INSERT INTO posts (title, body, pinned, created_at) VALUES (?, ?, ?, ?)",
            (title, body, pinned, int(time.time())),
        )
        assert result.lastrowid is not None
        return result.lastrowid
