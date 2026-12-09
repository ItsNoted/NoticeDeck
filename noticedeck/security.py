"""Password hashing, one-time setup, sessions, and login throttling."""

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from threading import BoundedSemaphore

from .db import connection

DEFAULT_USERNAME = "NoticeDeck"
DEFAULT_PASSWORD = "NoticeDeck"
COOKIE_NAME = "noticedeck_session"
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 256
MAX_PASSWORD_BYTES = 4 * MAX_PASSWORD_LENGTH
SETUP_CODE_FILENAME = "setup-code.txt"
SESSION_LIFETIMES = {"anonymous": 30 * 60, "setup": 10 * 60, "admin": 8 * 60 * 60}
LOGIN_WINDOW = 5 * 60
LOGIN_LIMIT = 8
GLOBAL_LOGIN_LIMIT = 48
_PASSWORD_WORKERS = BoundedSemaphore(4)


@dataclass(frozen=True, slots=True)
class Session:
    token_digest: str
    csrf: str
    stage: str


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _derive(password: str, salt: bytes) -> bytes:
    with _PASSWORD_WORKERS:
        return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{_derive(password, salt).hex()}"


def verify_password(password: str, encoded: str) -> bool:
    if len(password) > MAX_PASSWORD_LENGTH or len(password.encode()) > MAX_PASSWORD_BYTES:
        return False
    salt, expected = encoded.split(":")
    return hmac.compare_digest(_derive(password, bytes.fromhex(salt)), bytes.fromhex(expected))


def initialize_admin(path: Path, data_dir: Path) -> None:
    """Create the built-in account and a local-only setup code once."""
    code_file = data_dir / SETUP_CODE_FILENAME
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        admin = db.execute("SELECT must_change FROM admin WHERE id = 1").fetchone()
        if admin is not None:
            if not admin["must_change"]:
                code_file.unlink(missing_ok=True)
            return
        # Replace only an interrupted initialization that never committed its account.
        code = secrets.token_urlsafe(32)
        temporary = data_dir / f".setup-{secrets.token_hex(12)}"
        try:
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as output:
                output.write(code + "\n")
                output.flush()
                os.fsync(output.fileno())
            temporary.replace(code_file)
            db.execute(
                "INSERT INTO admin VALUES (1, ?, 1, ?)",
                (hash_password(DEFAULT_PASSWORD), _digest(code)),
            )
        finally:
            temporary.unlink(missing_ok=True)


def get_admin(path: Path) -> sqlite3.Row:
    with connection(path) as db:
        return db.execute("SELECT * FROM admin WHERE id = 1").fetchone()


def matches_setup_code(code: str, expected_digest: str | None) -> bool:
    return (
        expected_digest is not None
        and len(code) <= 128
        and hmac.compare_digest(_digest(code), expected_digest)
    )


def new_session(path: Path, stage: str, old: Session | None = None) -> tuple[Session, str]:
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    session = Session(_digest(token), secrets.token_urlsafe(24), stage)
    with connection(path) as db:
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        if old:
            db.execute("DELETE FROM sessions WHERE token_digest = ?", (old.token_digest,))
        db.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?)",
            (session.token_digest, session.csrf, stage, now + SESSION_LIFETIMES[stage]),
        )
    return session, token


def get_session(path: Path, token: str | None) -> Session | None:
    if not token or len(token) != 43:
        return None
    with connection(path) as db:
        row = db.execute(
            "SELECT token_digest, csrf, stage FROM sessions WHERE token_digest = ? AND expires_at > ?",
            (_digest(token), int(time.time())),
        ).fetchone()
    return Session(**dict(row)) if row else None


def destroy_session(path: Path, session: Session) -> None:
    with connection(path) as db:
        db.execute("DELETE FROM sessions WHERE token_digest = ?", (session.token_digest,))


def valid_csrf(session: Session | None, candidate: str) -> bool:
    return (
        session is not None
        and len(candidate) == len(session.csrf)
        and candidate.isascii()
        and hmac.compare_digest(session.csrf, candidate)
    )


def reserve_login_attempt(path: Path, source: str) -> bool:
    # Persist the limit so process restarts and multiple workers cannot reset it.
    now = int(time.time())
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM login_attempts WHERE attempted_at <= ?", (now - LOGIN_WINDOW,))
        total = db.execute("SELECT count(*) FROM login_attempts").fetchone()[0]
        count = db.execute(
            "SELECT count(*) FROM login_attempts WHERE source = ?", (source,)
        ).fetchone()[0]
        if count >= LOGIN_LIMIT or total >= GLOBAL_LOGIN_LIMIT:
            return False
        db.execute("INSERT INTO login_attempts VALUES (?, ?)", (source, now))
    return True


def rotate_initial_password(path: Path, data_dir: Path, session: Session, password: str) -> bool:
    encoded = hash_password(password)
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            "SELECT 1 FROM sessions WHERE token_digest = ? AND stage = 'setup' AND expires_at > ?",
            (session.token_digest, int(time.time())),
        ).fetchone():
            return False
        changed = db.execute(
            "UPDATE admin SET password_hash = ?, must_change = 0, setup_digest = NULL "
            "WHERE id = 1 AND must_change = 1",
            (encoded,),
        ).rowcount
        if changed != 1:
            return False
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM login_attempts")
    # The database already invalidated the code, even if a process stops before unlinking.
    (data_dir / SETUP_CODE_FILENAME).unlink(missing_ok=True)
    return True
