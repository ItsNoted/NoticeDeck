"""Notice and deck storage, queries, and presentation helpers."""

import hashlib
import re
import sqlite3
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from .db import DEFAULT_DECK_ID, connection

MAX_DECK_NAME = 48
MAX_DECK_DESCRIPTION = 160
MAX_NOTICE_LINK = 2048
MAX_NOTICE_LINK_LABEL = 80


def normalize_notice_link(value: str) -> str:
    """Accept only explicit HTTP(S) URLs for reader-facing links."""
    value = value.strip()
    if not value:
        return ""
    error = "Enter a full link starting with https:// or http://."
    if (
        len(value) > MAX_NOTICE_LINK
        or "\\" in value
        or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value)
    ):
        raise ValueError(error)
    try:
        address = urlsplit(value)
        valid = (
            address.scheme in {"http", "https"}
            and address.hostname
            and address.username is None
            and "%" not in address.hostname
            and address.port != 0
        )
    except ValueError as err:
        raise ValueError(error) from err
    if not valid:
        raise ValueError(error)
    return value


def normalize_notice_link_label(value: str, link_url: str) -> str:
    """Store a short plain-text label only when a link is present."""
    if not link_url:
        return ""
    value = " ".join(value.split())
    if len(value) > MAX_NOTICE_LINK_LABEL:
        raise ValueError(f"Use {MAX_NOTICE_LINK_LABEL} characters or fewer for the link label.")
    return value


def parse_notice_delivery(value: str) -> bool | None:
    if value not in {"", "push", "deck"}:
        raise ValueError("Choose whether to send a phone alert for this notice.")
    return None if not value else value == "push"


class DeckNotFound(ValueError):
    """A requested deck no longer exists as a public deck."""


class DeckConflict(ValueError):
    """Another deck owns the requested name or URL."""


class ProtectedDeck(ValueError):
    """Deleting this deck would violate its access policy."""


def relative_time(timestamp: int, now: int | None = None) -> str:
    age = max(0, (int(time.time()) if now is None else now) - timestamp)
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m"), (1, "s")):
        if age >= size:
            return f"{age // size}{unit} ago"
    return "0s ago"


def normalize_deck_name(name: str) -> tuple[str, str, str]:
    """Return a display name, uniqueness key, and URL-safe address."""
    name = " ".join(name.split())
    if not 1 <= len(name) <= MAX_DECK_NAME or not any(c.isalnum() for c in name):
        raise ValueError("Use a deck name with 1–48 characters, including a letter or number.")
    key = unicodedata.normalize("NFKC", name).casefold()
    ascii_key = unicodedata.normalize("NFKD", key).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_key).strip("-")
    if not slug:
        slug = "deck-" + hashlib.sha256(key.encode()).hexdigest()[:16]
    return name, key, slug


def _post(row, now: int) -> dict:
    timestamp = row["created_at"]
    return {
        "id": row["id"],
        "title": row["title"],
        "body": row["body"],
        "link_url": row["link_url"],
        "link_label": row["link_label"],
        "pinned": bool(row["pin_on_publish"] if row["scheduled_at"] is not None else row["pinned"]),
        "send_push": bool(row["send_push"]),
        "scheduled_at": (
            datetime.fromtimestamp(row["scheduled_at"], UTC).isoformat().replace("+00:00", "Z")
            if row["scheduled_at"] is not None
            else None
        ),
        "created_at": datetime.fromtimestamp(timestamp, UTC).isoformat().replace("+00:00", "Z"),
        "relative_time": relative_time(timestamp, now),
        "deck_id": row["deck_id"],
        "deck_slug": row["deck_slug"],
        "deck_name": row["deck_name"],
    }


def _deck(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "slug": row["slug"],
        "description": row["description"],
        "channel": f"deck:{row['id']}",
        "is_default": row["id"] == DEFAULT_DECK_ID,
        "latest_post": None,
        "is_protected": row["password_hash"] is not None,
        "rss_enabled": bool(row["rss_enabled"]),
        "protected_push": row["protected_push"],
    }


POST_SELECT = """
SELECT p.*, d.slug AS deck_slug, d.name AS deck_name
FROM posts AS p JOIN decks AS d ON d.id = p.deck_id
"""


def _lookup_deck(db: sqlite3.Connection, slug: str):
    return db.execute(
        "SELECT d.* FROM decks AS d JOIN deck_slugs AS s ON s.deck_id = d.id "
        "WHERE s.slug = ? AND d.archived = 0",
        (slug,),
    ).fetchone()


def list_decks(path: Path, *, include_latest: bool = False) -> list[dict]:
    with connection(path) as db:
        if include_latest:
            db.execute("BEGIN")
        decks = [
            _deck(row)
            for row in db.execute(
                "SELECT * FROM decks WHERE archived = 0 ORDER BY id <> ?, name_key, id",
                (DEFAULT_DECK_ID,),
            )
        ]
        if include_latest:
            now = int(time.time())
            latest = {
                row["deck_id"]: _post(row, now)
                for row in db.execute(
                    POST_SELECT + "WHERE d.archived = 0 AND p.id = ("
                    "SELECT q.id FROM posts AS q WHERE q.deck_id = d.id AND q.scheduled_at IS NULL "
                    "ORDER BY q.created_at DESC, q.id DESC LIMIT 1)"
                )
            }
            counts = {
                row["deck_id"]: row["notice_count"]
                for row in db.execute(
                    "SELECT deck_id, count(*) AS notice_count FROM posts WHERE scheduled_at IS NULL GROUP BY deck_id"
                )
            }
            for deck in decks:
                deck["latest_post"] = latest.get(deck["id"])
                deck["notice_count"] = counts.get(deck["id"], 0)
    return decks


def get_deck(path: Path, slug: str) -> dict | None:
    with connection(path) as db:
        row = _lookup_deck(db, slug)
    return _deck(row) if row is not None else None


def get_deck_access(path: Path, slug: str) -> tuple[dict, int] | None:
    with connection(path) as db:
        row = _lookup_deck(db, slug)
    return (_deck(row), row["password_version"]) if row is not None else None


def set_rss_enabled(path: Path, deck_id: int, enabled: bool) -> bool:
    with connection(path) as db:
        return (
            db.execute(
                "UPDATE decks SET rss_enabled = ? WHERE id = ? AND archived = 0",
                (int(enabled), deck_id),
            ).rowcount
            == 1
        )


def get_rss_feed(path: Path, slug: str) -> tuple[dict, list[dict]] | None:
    """Read access settings and notice contents from the same SQLite snapshot."""
    with connection(path) as db:
        db.execute("BEGIN")
        deck = _lookup_deck(db, slug)
        if deck is None or not deck["rss_enabled"] or deck["password_hash"] is not None:
            return None
        rows = db.execute(
            POST_SELECT + "WHERE d.id = ? AND p.scheduled_at IS NULL "
            "ORDER BY p.created_at DESC, p.id DESC LIMIT 50",
            (deck["id"],),
        ).fetchall()
    now = int(time.time())
    return _deck(deck), [_post(row, now) for row in rows]


def get_post_deck(path: Path, post_id: int) -> tuple[dict, int] | None:
    if not 0 < post_id <= 2**63 - 1:
        return None
    with connection(path) as db:
        row = db.execute(
            "SELECT d.* FROM posts p JOIN decks d ON p.deck_id = d.id "
            "WHERE p.id = ? AND d.archived = 0 AND p.scheduled_at IS NULL",
            (post_id,),
        ).fetchone()
    return (_deck(row), row["password_version"]) if row is not None else None


def create_deck(path: Path, name: str, description: str = "") -> str:
    name, key, slug = normalize_deck_name(name)
    description = description.strip()
    if len(description) > MAX_DECK_DESCRIPTION:
        raise ValueError("Use at most 160 characters for the description.")
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM deck_slugs WHERE slug = ?", (slug,)).fetchone():
            raise DeckConflict("That deck URL is already in use or reserved.")
        if db.execute("SELECT 1 FROM decks WHERE name_key = ? AND archived = 0", (key,)).fetchone():
            raise DeckConflict("A deck already has that name.")
        result = db.execute(
            "INSERT INTO decks (name, name_key, slug, description) VALUES (?, ?, ?, ?)",
            (name, key, slug, description),
        )
        db.execute("INSERT INTO deck_slugs VALUES (?, ?)", (slug, result.lastrowid))
    return slug


def rename_deck(path: Path, deck_slug: str, name: str) -> str:
    name, key, slug = normalize_deck_name(name)
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        deck = _lookup_deck(db, deck_slug)
        if deck is None:
            raise DeckNotFound()
        deck_id = deck["id"]
        existing = db.execute("SELECT deck_id FROM deck_slugs WHERE slug = ?", (slug,)).fetchone()
        if existing is not None and existing["deck_id"] != deck_id:
            raise DeckConflict("That deck URL is already in use or reserved.")
        if db.execute(
            "SELECT 1 FROM decks WHERE name_key = ? AND id <> ? AND archived = 0",
            (key, deck_id),
        ).fetchone():
            raise DeckConflict("A deck already has that name.")
        if existing is None:
            db.execute("INSERT INTO deck_slugs VALUES (?, ?)", (slug, deck_id))
        db.execute(
            "UPDATE decks SET name = ?, name_key = ?, slug = ? WHERE id = ?",
            (name, key, slug, deck_id),
        )
    return slug


def delete_deck(path: Path, deck_slug: str) -> None:
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        deck = _lookup_deck(db, deck_slug)
        if deck is None:
            raise DeckNotFound()
        if deck["id"] == DEFAULT_DECK_ID:
            raise ProtectedDeck("The default deck can’t be deleted.")
        if (
            deck["password_hash"] is not None
            and db.execute(
                "SELECT 1 FROM posts WHERE deck_id = ? LIMIT 1", (deck["id"],)
            ).fetchone()
        ):
            raise ProtectedDeck(
                "Make this deck public before moving its notices to the default deck."
            )
        if db.execute(
            "SELECT 1 FROM posts WHERE deck_id = ? AND scheduled_at IS NOT NULL LIMIT 1",
            (deck["id"],),
        ).fetchone():
            raise ProtectedDeck("Cancel this deck’s scheduled notices before deleting it.")
        db.execute("DELETE FROM push_decks WHERE deck_id = ?", (deck["id"],))
        db.execute(
            "DELETE FROM push_clients WHERE owner_digest NOT IN (SELECT owner_digest FROM push_decks)"
        )
        db.execute("DELETE FROM deck_grants WHERE deck_id = ?", (deck["id"],))
        # Moving notices must not displace the default deck's existing pin.
        db.execute(
            "UPDATE posts SET pinned = 0 WHERE deck_id = ? AND pinned = 1 "
            "AND EXISTS (SELECT 1 FROM posts WHERE deck_id = ? AND pinned = 1)",
            (deck["id"], DEFAULT_DECK_ID),
        )
        db.execute(
            "UPDATE posts SET deck_id = ? WHERE deck_id = ?",
            (DEFAULT_DECK_ID, deck["id"]),
        )
        db.execute("UPDATE decks SET archived = 1 WHERE id = ?", (deck["id"],))


def list_posts(
    path: Path,
    deck_id: int = DEFAULT_DECK_ID,
    *,
    newest_first: bool = False,
    version: int | None = None,
) -> list[dict]:
    order = (
        "p.created_at DESC, p.id DESC"
        if newest_first
        else "p.pinned DESC, p.created_at DESC, p.id DESC"
    )
    protection_check = " AND d.password_version = ?" if version is not None else ""
    params = (deck_id, version) if version is not None else (deck_id,)
    with connection(path) as db:
        rows = db.execute(
            POST_SELECT + "WHERE d.id = ? AND d.archived = 0 AND p.scheduled_at IS NULL"
            f"{protection_check} ORDER BY {order} LIMIT 50",
            params,
        ).fetchall()
    now = int(time.time())
    return [_post(row, now) for row in rows]


def get_post(path: Path, post_id: int, *, access: tuple[int, int] | None = None) -> dict | None:
    if not 0 < post_id <= 2**63 - 1:
        return None
    protection_check = " AND d.id = ? AND d.password_version = ?" if access else ""
    with connection(path) as db:
        row = db.execute(
            POST_SELECT
            + "WHERE p.id = ? AND d.archived = 0 AND p.scheduled_at IS NULL"
            + protection_check,
            (post_id, *access) if access else (post_id,),
        ).fetchone()
    return _post(row, int(time.time())) if row else None


def create_post(path: Path, title: str, body: str, pinned: bool, deck_slug: str = "general") -> int:
    post_id, _ = create_post_for_delivery(path, title, body, pinned, deck_slug)
    return post_id


def create_post_for_delivery(
    path: Path,
    title: str,
    body: str,
    pinned: bool,
    deck_slug: str,
    *,
    link_url: str = "",
    link_label: str = "",
    scheduled_at: int | None = None,
    send_push: bool = True,
) -> tuple[int, tuple[int, int] | None]:
    link_url = normalize_notice_link(link_url)
    link_label = normalize_notice_link_label(link_label, link_url)
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        deck = _lookup_deck(db, deck_slug)
        if deck is None:
            raise DeckNotFound()
        if pinned and scheduled_at is None:
            db.execute(
                "UPDATE posts SET pinned = 0 WHERE deck_id = ? AND pinned = 1", (deck["id"],)
            )
        result = db.execute(
            "INSERT INTO posts (id, title, body, pinned, created_at, deck_id, "
            "link_url, link_label, scheduled_at, pin_on_publish, send_push) "
            "VALUES (MAX(COALESCE((SELECT MAX(id) FROM posts), 0), "
            "COALESCE((SELECT MAX(id) FROM deleted_post_ids), 0)) + 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                title,
                body,
                pinned and scheduled_at is None,
                int(time.time()),
                deck["id"],
                link_url,
                link_label,
                scheduled_at,
                pinned and scheduled_at is not None,
                send_push,
            ),
        )
        assert result.lastrowid is not None
        identity = (deck["id"], deck["push_revision"])
        eligible = deck["password_hash"] is None or deck["protected_push"] != "off"
        return (
            result.lastrowid,
            identity if send_push and eligible and scheduled_at is None else None,
        )


def get_deck_post(path: Path, deck_id: int, post_id: int) -> dict | None:
    if not 0 < post_id <= 2**63 - 1:
        return None
    with connection(path) as db:
        row = db.execute(
            POST_SELECT + "WHERE p.id = ? AND p.deck_id = ? AND d.archived = 0",
            (post_id, deck_id),
        ).fetchone()
    return _post(row, int(time.time())) if row else None


def update_deck_post(
    path: Path,
    deck_id: int,
    post_id: int,
    title: str,
    body: str,
    pinned: bool,
    *,
    link_url: str = "",
    link_label: str = "",
    scheduled_at: int | None = None,
    send_push: bool | None = None,
) -> bool:
    if not 0 < post_id <= 2**63 - 1:
        return False
    link_url = normalize_notice_link(link_url)
    link_label = normalize_notice_link_label(link_label, link_url)
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        if scheduled_at is not None:
            return (
                db.execute(
                    "UPDATE posts SET title = ?, body = ?, link_url = ?, link_label = ?, "
                    "scheduled_at = ?, pin_on_publish = ?, send_push = COALESCE(?, send_push) "
                    "WHERE id = ? AND deck_id = ? AND scheduled_at IS NOT NULL "
                    "AND EXISTS (SELECT 1 FROM decks WHERE id = posts.deck_id AND archived = 0)",
                    (
                        title,
                        body,
                        link_url,
                        link_label,
                        scheduled_at,
                        pinned,
                        send_push,
                        post_id,
                        deck_id,
                    ),
                ).rowcount
                == 1
            )
        if pinned:
            if (
                db.execute(
                    POST_SELECT + "WHERE p.id = ? AND p.deck_id = ? AND d.archived = 0 "
                    "AND p.scheduled_at IS NULL",
                    (post_id, deck_id),
                ).fetchone()
                is None
            ):
                return False
            db.execute(
                "UPDATE posts SET pinned = 0 WHERE deck_id = ? AND pinned = 1 AND id <> ?",
                (deck_id, post_id),
            )
        result = db.execute(
            "UPDATE posts SET title = ?, body = ?, pinned = ?, link_url = ?, link_label = ? "
            "WHERE id = ? AND deck_id = ? AND scheduled_at IS NULL "
            "AND EXISTS (SELECT 1 FROM decks WHERE id = posts.deck_id AND archived = 0)",
            (title, body, pinned, link_url, link_label, post_id, deck_id),
        )
        return result.rowcount == 1


def delete_deck_post(path: Path, deck_id: int, post_id: int) -> bool:
    if not 0 < post_id <= 2**63 - 1:
        return False
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        result = db.execute(
            "DELETE FROM posts WHERE id = ? AND deck_id = ? "
            "AND EXISTS (SELECT 1 FROM decks WHERE id = posts.deck_id AND archived = 0)",
            (post_id, deck_id),
        )
        if result.rowcount != 1:
            return False
        db.execute("INSERT INTO deleted_post_ids (id) VALUES (?)", (post_id,))
        return True


def list_admin_posts(path: Path, deck_id: int, page: int) -> tuple[list[dict], bool]:
    page_size = 50
    with connection(path) as db:
        rows = db.execute(
            POST_SELECT + "WHERE p.deck_id = ? AND d.archived = 0 AND p.scheduled_at IS NULL "
            "ORDER BY p.created_at DESC, p.id DESC LIMIT ? OFFSET ?",
            (deck_id, page_size + 1, (page - 1) * page_size),
        ).fetchall()
    now = int(time.time())
    return [_post(row, now) for row in rows[:page_size]], len(rows) > page_size


def list_scheduled_posts(path: Path, deck_id: int) -> list[dict]:
    with connection(path) as db:
        rows = db.execute(
            POST_SELECT + "WHERE p.deck_id = ? AND d.archived = 0 "
            "AND p.scheduled_at IS NOT NULL ORDER BY p.scheduled_at, p.id",
            (deck_id,),
        ).fetchall()
    now = int(time.time())
    return [_post(row, now) for row in rows]
