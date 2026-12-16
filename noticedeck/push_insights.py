"""Aggregate Web Push metrics and unlinkable, once-only notification tap receipts."""
import hashlib
import hmac
import re
import secrets
import time

from .db import connection

TAP_TTL = 7 * 86400
TOKEN = re.compile(r"([1-9][0-9]{0,18})\.([1-9][0-9]{0,10})\.([a-f0-9]{32})\.([a-f0-9]{64})", re.ASCII)
OUTCOMES = {"accepted", "failed", "expired"}


def start_notice(path, post_id, identity):
    with connection(path) as db:
        db.execute("DELETE FROM notice_push_tap_replays WHERE expires_at<=?", (int(time.time()),))
        return bool(db.execute(
            """INSERT OR IGNORE INTO notice_push_totals (post_id)
               SELECT p.id FROM posts p JOIN decks d ON d.id=p.deck_id
               WHERE p.id=? AND p.scheduled_at IS NULL AND p.send_push=1
               AND d.id=? AND d.push_revision=? AND d.archived=0""",
            (post_id, *identity),
        ).rowcount or db.execute(
            "SELECT 1 FROM notice_push_totals WHERE post_id=?", (post_id,),
        ).fetchone())


def begin_attempt(path, post_id):
    with connection(path) as db:
        return bool(db.execute(
            "UPDATE notice_push_totals SET attempts=attempts+1 WHERE post_id=?", (post_id,),
        ).rowcount)


def finish_attempt(path, post_id, outcome):
    if outcome not in OUTCOMES:
        raise ValueError("Unknown push outcome")
    with connection(path) as db:
        db.execute(f"UPDATE notice_push_totals SET {outcome}={outcome}+1 WHERE post_id=?", (post_id,))


def _sign(key, signed):
    return hmac.digest(key.encode(), ("noticedeck:push-tap:v1:" + signed).encode("ascii"), "sha256").hex()


def issue_tap_token(post_id, key, *, now=None):
    now = int(time.time()) if now is None else now
    body = f"{post_id}.{now + TAP_TTL}.{secrets.token_hex(16)}"
    return f"{body}.{_sign(key, body)}"


def record_tap(path, token, *, now=None):
    match = TOKEN.fullmatch(token)
    if not match:
        return False
    post_id, expiry = map(int, match.groups()[:2])
    now = int(time.time()) if now is None else now
    if post_id > 2**63-1 or not now < expiry <= now + TAP_TTL:
        return False
    digest = hashlib.sha256(token.encode("ascii")).hexdigest()
    with connection(path) as db:
        # Invalid input never takes a write lock. Auth is an unguessable receipt,
        # not a subscriber cookie, so restricted deck taps need no identity data.
        config = db.execute("SELECT private_key FROM push_settings WHERE id=1").fetchone()
        if not config or not hmac.compare_digest(match[4], _sign(config[0], token.rsplit(".", 1)[0])):
            return False
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM notice_push_tap_replays WHERE expires_at<=?", (now,))
        inserted = db.execute(
            """INSERT OR IGNORE INTO notice_push_tap_replays (digest, expires_at)
               SELECT ?,? FROM notice_push_totals WHERE post_id=? AND attempts>0""",
            (digest, expiry, post_id),
        ).rowcount
        if inserted:
            db.execute("UPDATE notice_push_totals SET taps=taps+1 WHERE post_id=?", (post_id,))
        return bool(inserted)


def report(path, page, *, page_size=30):
    with connection(path) as db:
        db.execute("BEGIN")
        # Pruning on valid receipts is sufficient for replay safety; expired
        # nonce hashes contain no notice or subscriber ID.
        flag = db.execute("SELECT enabled FROM push_settings WHERE id=1").fetchone()
        decks = [dict(row) for row in db.execute(
            """SELECT d.name, count(c.owner_digest) AS subscriptions
               FROM decks d LEFT JOIN push_decks s ON s.deck_id=d.id
               LEFT JOIN push_clients c ON c.owner_digest=s.owner_digest
                 AND (d.password_hash IS NULL OR d.protected_push<>'off')
               WHERE d.archived=0
               GROUP BY d.id ORDER BY d.id<>1, d.name_key, d.id"""
        )]
        notices = [dict(row) for row in db.execute(
            """SELECT p.title, p.created_at, p.scheduled_at, p.send_push, d.name AS deck_name,
                      t.attempts, t.accepted, t.failed, t.expired, t.taps,
                      t.attempts-t.accepted-t.failed-t.expired AS unresolved
               FROM posts p JOIN decks d ON d.id=p.deck_id
               LEFT JOIN notice_push_totals t ON t.post_id=p.id
               WHERE d.archived=0
               ORDER BY p.scheduled_at IS NULL, COALESCE(p.scheduled_at, p.created_at) DESC, p.id DESC
               LIMIT ? OFFSET ?""",
            (page_size+1, (page-1)*page_size),
        )]
        return decks, notices[:page_size], len(notices)>page_size, bool(flag and flag[0])
