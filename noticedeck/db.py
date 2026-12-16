"""SQLite connections and the small on-disk schema."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS push_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    contact TEXT NOT NULL,
    private_key TEXT NOT NULL,
    public_key TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS push_clients (
    owner_digest TEXT PRIMARY KEY,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    next_test INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS site_branding (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL,
    logo_mode TEXT NOT NULL DEFAULT 'inherit' CHECK (logo_mode IN ('inherit', 'none', 'custom')),
    logo_hash TEXT,
    logo BLOB,
    CHECK ((logo_mode = 'custom' AND logo IS NOT NULL AND logo_hash IS NOT NULL) OR
           (logo_mode <> 'custom' AND logo IS NULL AND logo_hash IS NULL))
);
CREATE TABLE IF NOT EXISTS admin (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    password_hash TEXT NOT NULL,
    must_change INTEGER NOT NULL CHECK (must_change IN (0, 1)),
    setup_digest TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token_digest TEXT PRIMARY KEY,
    csrf TEXT NOT NULL,
    stage TEXT NOT NULL CHECK (stage IN ('anonymous', 'setup', 'admin')),
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions (expires_at);
CREATE TABLE IF NOT EXISTS login_attempts (
    source TEXT NOT NULL,
    attempted_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS login_attempts_time ON login_attempts (attempted_at);
CREATE INDEX IF NOT EXISTS login_attempts_source_time
    ON login_attempts (source, attempted_at);
"""


DEFAULT_DECK_ID = 1
DECK_SCHEMA = """
CREATE TABLE IF NOT EXISTS decks (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    CHECK (id <> 1 OR archived = 0)
)
"""
DECK_SLUG_SCHEMA = """
CREATE TABLE IF NOT EXISTS deck_slugs (
    slug TEXT PRIMARY KEY NOT NULL,
    deck_id INTEGER NOT NULL REFERENCES decks(id)
)
"""
PROTECTION_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS deck_grants (
        token_digest TEXT PRIMARY KEY,
        deck_id INTEGER NOT NULL REFERENCES decks(id),
        version INTEGER NOT NULL,
        expires_at INTEGER NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS deck_grants_deck ON deck_grants (deck_id)",
    "CREATE INDEX IF NOT EXISTS deck_grants_expiry ON deck_grants (expires_at)",
    """CREATE TABLE IF NOT EXISTS deck_unlock_attempts (
        deck_id INTEGER NOT NULL REFERENCES decks(id),
        source TEXT NOT NULL,
        attempted_at INTEGER NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS deck_unlock_time ON deck_unlock_attempts (attempted_at)",
    "CREATE INDEX IF NOT EXISTS deck_unlock_deck_source ON deck_unlock_attempts (deck_id, source)",
)
POST_SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    link_url TEXT NOT NULL DEFAULT '',
    link_label TEXT NOT NULL DEFAULT '',
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    created_at INTEGER NOT NULL,
    deck_id INTEGER NOT NULL DEFAULT 1 REFERENCES decks(id)
)
"""


def migrate_decks(db: sqlite3.Connection) -> None:
    """Upgrade a pre-deck notice table without changing public post IDs."""
    db.execute("BEGIN IMMEDIATE")
    db.execute(DECK_SCHEMA)
    db.execute(DECK_SLUG_SCHEMA)
    deck_cols = {row["name"] for row in db.execute("PRAGMA table_info(decks)")}
    if "password_hash" not in deck_cols:
        db.execute("ALTER TABLE decks ADD COLUMN password_hash TEXT")
        db.execute("ALTER TABLE decks ADD COLUMN password_version INTEGER NOT NULL DEFAULT 0")
    if "protected_push" not in deck_cols:
        db.execute(
            "ALTER TABLE decks ADD COLUMN protected_push TEXT NOT NULL DEFAULT 'off' "
            "CHECK (protected_push IN ('off', 'generic', 'message'))"
        )
    if "push_revision" not in deck_cols:
        db.execute("ALTER TABLE decks ADD COLUMN push_revision INTEGER NOT NULL DEFAULT 0")
    if "rss_enabled" not in deck_cols:
        db.execute(
            "ALTER TABLE decks ADD COLUMN rss_enabled INTEGER NOT NULL DEFAULT 1 "
            "CHECK (rss_enabled IN (0, 1))"
        )
    db.execute("""
        CREATE TABLE IF NOT EXISTS push_decks (
            owner_digest TEXT NOT NULL REFERENCES push_clients(owner_digest) ON DELETE CASCADE,
            deck_id INTEGER NOT NULL REFERENCES decks(id),
            PRIMARY KEY (owner_digest, deck_id)
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS push_decks_id ON push_decks (deck_id)")
    for statement in PROTECTION_SCHEMA:
        db.execute(statement)
    db.execute(
        "INSERT OR IGNORE INTO decks (id, name, name_key, slug) VALUES (?, ?, ?, ?)",
        (DEFAULT_DECK_ID, "General", "general", "general"),
    )
    db.execute(
        "INSERT OR IGNORE INTO deck_slugs (slug, deck_id) VALUES (?, ?)",
        ("general", DEFAULT_DECK_ID),
    )
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS decks_active_name ON decks (name_key) WHERE archived = 0"
    )
    cols = {row["name"] for row in db.execute("PRAGMA table_info(posts)")}
    if cols and "deck_id" not in cols:
        db.execute("ALTER TABLE posts RENAME TO posts_before_decks")
        db.execute(POST_SCHEMA)
        db.execute(
            "INSERT INTO posts (id, title, body, pinned, created_at, deck_id) "
            "SELECT id, title, body, pinned, created_at, ? FROM posts_before_decks",
            (DEFAULT_DECK_ID,),
        )
        db.execute("DROP TABLE posts_before_decks")
    else:
        db.execute(POST_SCHEMA)
        if cols and "link_url" not in cols:
            db.execute("ALTER TABLE posts ADD COLUMN link_url TEXT NOT NULL DEFAULT ''")
        if cols and "link_label" not in cols:
            db.execute("ALTER TABLE posts ADD COLUMN link_label TEXT NOT NULL DEFAULT ''")
    columns = {row["name"] for row in db.execute("PRAGMA table_info(posts)")}
    if "scheduled_at" not in columns:
        db.execute("ALTER TABLE posts ADD COLUMN scheduled_at INTEGER")
        db.execute(
            "ALTER TABLE posts ADD COLUMN pin_on_publish INTEGER NOT NULL DEFAULT 0 "
            "CHECK (pin_on_publish IN (0, 1))"
        )
    if "send_push" not in columns:
        db.execute(
            "ALTER TABLE posts ADD COLUMN send_push INTEGER NOT NULL DEFAULT 1 "
            "CHECK (send_push IN (0, 1))"
        )
    db.execute(
        "CREATE INDEX IF NOT EXISTS posts_due ON posts (scheduled_at, id) "
        "WHERE scheduled_at IS NOT NULL"
    )
    db.execute("CREATE TABLE IF NOT EXISTS deleted_post_ids (id INTEGER PRIMARY KEY)")
    db.execute(
        "CREATE INDEX IF NOT EXISTS posts_deck_feed_order "
        "ON posts (deck_id, pinned DESC, created_at DESC, id DESC)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS posts_deck_latest ON posts (deck_id, created_at DESC, id DESC)"
    )
    # Keep the first pin readers already saw; only clear the older pin flags.
    db.execute("""
        UPDATE posts AS old SET pinned = 0
        WHERE old.pinned = 1 AND EXISTS (
            SELECT 1 FROM posts AS kept
            WHERE kept.deck_id = old.deck_id AND kept.pinned = 1
              AND (kept.created_at, kept.id) > (old.created_at, old.id)
        )
    """)
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS posts_one_pin_per_deck ON posts (deck_id) WHERE pinned = 1"
    )


def migrate_push_insights(db: sqlite3.Connection) -> None:
    """Introduce aggregate tables without backfilling historical sends."""
    db.execute("""CREATE TABLE IF NOT EXISTS notice_push_totals (
        post_id INTEGER PRIMARY KEY REFERENCES posts(id) ON DELETE CASCADE,
        attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
        accepted INTEGER NOT NULL DEFAULT 0 CHECK (accepted >= 0),
        failed INTEGER NOT NULL DEFAULT 0 CHECK (failed >= 0),
        expired INTEGER NOT NULL DEFAULT 0 CHECK (expired >= 0),
        taps INTEGER NOT NULL DEFAULT 0 CHECK (taps >= 0),
        CHECK (accepted + failed + expired <= attempts)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS notice_push_tap_replays (
        digest TEXT PRIMARY KEY NOT NULL,
        expires_at INTEGER NOT NULL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS notice_push_tap_expiry ON notice_push_tap_replays (expires_at)")
    db.execute("DELETE FROM notice_push_tap_replays WHERE expires_at<=unixepoch()")


def prepare_database(data_dir: Path) -> Path:
    data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = data_dir / "noticedeck.sqlite3"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    os.close(fd)
    with connection(path) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(SCHEMA)
        migrate_decks(db)
        migrate_push_insights(db)
    return path


@contextmanager
def connection(path: Path) -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()
