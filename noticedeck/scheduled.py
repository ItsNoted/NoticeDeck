"""Persist pending notices and publish due records before dispatching Web Push."""

import asyncio
import logging
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from .db import connection
from .push import deliver_notice
from .settings import Settings

logger = logging.getLogger(__name__)


def parse_schedule(local: str, utc: str, *, required: bool = False) -> int | None:
    if not local and not utc and not required:
        return None
    error = "Choose a future date and time. Your browser’s local time zone is used."
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", local) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:00\.000Z", utc
    ):
        raise ValueError(error)
    try:
        epoch = int(datetime.fromisoformat(utc).timestamp())
        wall = int(datetime.fromisoformat(local).replace(tzinfo=UTC).timestamp())
    except (ValueError, OverflowError) as exc:
        raise ValueError(error) from exc
    if epoch <= int(time.time()) or abs(epoch - wall) > 14 * 3600:
        raise ValueError(error)
    return epoch


def claim_due(path: Path, now: int) -> tuple[int, tuple[int, int] | None] | None:
    """Commit publication and an exclusive alert claim before any network operation."""
    with connection(path) as db:
        row = db.execute("SELECT 1 FROM posts WHERE scheduled_at <= ? LIMIT 1", (now,)).fetchone()
        if row is None:
            return None
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """SELECT p.id, p.deck_id, p.pin_on_publish, d.push_revision,
                      p.send_push = 1 AND (d.password_hash IS NULL OR d.protected_push <> 'off')
                      AS eligible
               FROM posts AS p JOIN decks AS d ON d.id = p.deck_id
               WHERE d.archived = 0 AND p.scheduled_at <= ?
               ORDER BY p.scheduled_at, p.id LIMIT 1""",
            (now,),
        ).fetchone()
        if row is None:
            return None
        if row["pin_on_publish"]:
            db.execute("UPDATE posts SET pinned=0 WHERE deck_id=? AND pinned=1", (row["deck_id"],))
        db.execute(
            "UPDATE posts SET created_at=?, pinned=pin_on_publish, "
            "scheduled_at=NULL, pin_on_publish=0 WHERE id=?",
            (now, row["id"]),
        )
        identity = (row["deck_id"], row["push_revision"]) if row["eligible"] else None
        return row["id"], identity


def publish_next(path: Path, settings: Settings, *, now: int | None = None) -> bool:
    claimed = claim_due(path, int(time.time()) if now is None else now)
    if claimed is None:
        return False
    post_id, identity = claimed
    if identity is not None:
        # Like immediate notices, delivery is best effort. Don't replay after a crash
        # or uncertain network response: a second attempt can duplicate phone alerts.
        deliver_notice(path, post_id, identity, settings)
    return True


async def run(path: Path, settings: Settings, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if await asyncio.to_thread(publish_next, path, settings):
                continue
        except Exception:
            logger.exception("Scheduled notice publishing or delivery failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except TimeoutError:
            pass
