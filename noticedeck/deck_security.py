"""Password state and short-lived grants for one deck, independent of its slug."""

import hashlib
import secrets
import time
from pathlib import Path

from .db import connection
from .security import LOGIN_LIMIT, LOGIN_WINDOW, hash_password, verify_password

DECK_WINDOW_LIMIT = 32
GRANT_LIFETIME = 8 * 60 * 60


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def grant_cookie_name(deck_id: int) -> str:
    return f"noticedeck_deck_{deck_id}"


def revoke_push(db, deck_id: int) -> None:
    db.execute("DELETE FROM push_decks WHERE deck_id=?", (deck_id,))
    db.execute(
        "DELETE FROM push_clients WHERE owner_digest NOT IN (SELECT owner_digest FROM push_decks)"
    )


def change_protection(path: Path, deck_id: int, password: str | None) -> bool:
    password_hash = hash_password(password) if password is not None else None
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute(
            "UPDATE decks SET password_hash = ?, password_version = password_version + 1, "
            "push_revision = push_revision + 1, "
            "protected_push = CASE WHEN ? IS NULL OR password_hash IS NULL "
            "THEN 'off' ELSE protected_push END "
            "WHERE id = ? AND archived = 0",
            (password_hash, password_hash, deck_id),
        ).rowcount
        if changed:
            revoke_push(db, deck_id)
        db.execute("DELETE FROM deck_grants WHERE deck_id = ?", (deck_id,))
        db.execute("DELETE FROM deck_unlock_attempts WHERE deck_id = ?", (deck_id,))
    return changed == 1


def get_grant(path: Path, deck_id: int, version: int, token: str | None) -> bool:
    with connection(path) as db:
        return has_grant(db, deck_id, version, token)


def has_grant(db, deck_id: int, version: int, token: str | None) -> bool:
    if not token or len(token) != 43 or not token.isascii():
        return False
    return db.execute(
        "SELECT 1 FROM deck_grants WHERE token_digest = ? AND deck_id = ? "
        "AND version = ? AND expires_at > ?",
        (_digest(token), deck_id, version, int(time.time())),
    ).fetchone() is not None


def unlock(
    path: Path, deck_id: int, version: int, source: str, password: str
) -> tuple[int, str | None]:
    now = int(time.time())
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        deck = db.execute(
            "SELECT password_hash FROM decks WHERE id = ? AND password_version = ? AND archived = 0",
            (deck_id, version),
        ).fetchone()
        if deck is None or deck["password_hash"] is None:
            return 409, None
        db.execute(
            "DELETE FROM deck_unlock_attempts WHERE attempted_at <= ?", (now - LOGIN_WINDOW,)
        )
        total, local = db.execute(
            "SELECT count(*), count(CASE WHEN source = ? THEN 1 END) "
            "FROM deck_unlock_attempts WHERE deck_id = ?",
            (source, deck_id),
        ).fetchone()
        if total >= DECK_WINDOW_LIMIT or local >= LOGIN_LIMIT:
            return 429, None
        db.execute("INSERT INTO deck_unlock_attempts VALUES (?, ?, ?)", (deck_id, source, now))
    if not verify_password(password, deck["password_hash"]):
        return 401, None
    token = secrets.token_urlsafe(32)
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM deck_grants WHERE expires_at <= ?", (int(time.time()),))
        issued = db.execute(
            "INSERT INTO deck_grants SELECT ?, id, password_version, ? FROM decks "
            "WHERE id = ? AND password_version = ? AND password_hash IS NOT NULL AND archived = 0",
            (_digest(token), int(time.time()) + GRANT_LIFETIME, deck_id, version),
        ).rowcount
    return (200, token) if issued == 1 else (409, None)
