"""Web Push credentials, personal preferences, and bounded notification transport."""

import hashlib
import ipaddress
import json
import re
import socket
import sqlite3
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from pathlib import Path
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pywebpush import WebPushException, webpush

from .db import connection

MAX_CLIENTS = 500
MAX_DECKS = 48
TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$", re.ASCII)
B64 = re.compile(r"^[A-Za-z0-9_-]+={0,2}$", re.ASCII)
EMAIL = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$", re.ASCII
)
ENDPOINTS = {
    "fcm.googleapis.com": r"/fcm/send/[A-Za-z0-9_:.-]+",
    "updates.push.services.mozilla.com": r"/(?:wpush|push)/v[12]/[A-Za-z0-9_=-]+",
    "web.push.apple.com": r"/[A-Za-z0-9_=-]+",
}


def owner_digest(owner: str) -> str:
    if not TOKEN.fullmatch(owner):
        raise ValueError("Invalid browser key.")
    return hashlib.sha256(owner.encode()).hexdigest()


def check_endpoint(endpoint: str) -> str:
    if not 1 <= len(endpoint) <= 2048 or not endpoint.isascii() or not endpoint.isprintable():
        raise ValueError("This browser push service is not supported.")
    url = urlsplit(endpoint)
    rule = ENDPOINTS.get(url.hostname)
    if (
        url.scheme != "https"
        or not rule
        or url.netloc not in (url.hostname, f"{url.hostname}:443")
        or not re.fullmatch(rule, url.path)
        or endpoint != f"https://{url.netloc}{url.path}"
    ):
        raise ValueError("This browser push service is not supported.")
    return url.hostname


def check_keys(public: str, auth: str) -> None:
    def decode(value, limit):
        if not 1 <= len(value) <= limit or not B64.fullmatch(value):
            raise ValueError("Invalid browser subscription.")
        return urlsafe_b64decode(value.rstrip("=") + "=" * (-len(value.rstrip("=")) % 4))

    raw = decode(public, 88)
    if len(raw) != 65 or raw[0] != 4 or len(decode(auth, 24)) != 16:
        raise ValueError("Invalid browser subscription.")
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)


def settings(path: Path):
    with connection(path) as db:
        return db.execute("SELECT * FROM push_settings WHERE id = 1").fetchone()


def configure(path: Path, contact: str, enabled: bool) -> None:
    contact = contact.strip()
    if len(contact) > 192 or not EMAIL.fullmatch(contact):
        raise ValueError("Enter a valid contact email for your site.")
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM push_settings WHERE id=1").fetchone():
            db.execute(
                "UPDATE push_settings SET enabled=?, contact=? WHERE id=1", (enabled, contact)
            )
            return
        private = ec.generate_private_key(ec.SECP256R1())
        pem = private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode("ascii")
        public = private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        db.execute(
            "INSERT INTO push_settings VALUES (1, ?, ?, ?, ?)",
            (enabled, contact, pem, urlsafe_b64encode(public).decode().rstrip("=")),
        )


def _public_decks(db, ids):
    return [
        row["id"]
        for row in db.execute(
            "SELECT id FROM decks WHERE archived=0 AND password_hash IS NULL ORDER BY id"
        )
        if row["id"] in ids
    ]


def get_preferences(path: Path, owner: str) -> list[int]:
    digest = owner_digest(owner)
    with connection(path) as db:
        ids = {
            row[0]
            for row in db.execute("SELECT deck_id FROM push_decks WHERE owner_digest=?", (digest,))
        }
        return _public_decks(db, ids)


def save_preferences(path: Path, owner: str, ids: list[int], subscription=None) -> None:
    digest = owner_digest(owner)
    if len(ids) > MAX_DECKS or any(type(i) is not int or not 0 < i < 2**63 for i in ids):
        raise ValueError("Choose valid public decks.")
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        if not ids:
            db.execute("DELETE FROM push_clients WHERE owner_digest=?", (digest,))
            return
        config = db.execute("SELECT enabled FROM push_settings WHERE id=1").fetchone()
        if not config or not config["enabled"]:
            raise ValueError("Phone alerts aren’t enabled.")
        chosen = _public_decks(db, set(ids))
        if len(chosen) != len(set(ids)) or subscription is None:
            raise ValueError("Choose valid public decks.")
        endpoint, public, auth = subscription
        check_endpoint(endpoint)
        check_keys(public, auth)
        existing = db.execute(
            "SELECT 1 FROM push_clients WHERE owner_digest=?", (digest,)
        ).fetchone()
        if (
            existing is None
            and db.execute("SELECT count(*) FROM push_clients").fetchone()[0] >= MAX_CLIENTS
        ):
            raise ValueError("This board has reached its browser limit.")
        try:
            db.execute(
                "INSERT INTO push_clients (owner_digest, endpoint, p256dh, auth) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(owner_digest) DO UPDATE SET endpoint=excluded.endpoint, p256dh=excluded.p256dh, auth=excluded.auth",
                (digest, endpoint, public, auth),
            )
        except sqlite3.IntegrityError:
            raise ValueError(
                "This browser subscription needs to be reset on this device."
            ) from None
        db.execute("DELETE FROM push_decks WHERE owner_digest=?", (digest,))
        db.executemany("INSERT INTO push_decks VALUES (?, ?)", [(digest, i) for i in chosen])


class NoRedirectSession(requests.Session):
    def __init__(self):
        super().__init__()
        self.trust_env = False

    def post(self, url, **kwargs):
        host = check_endpoint(url)
        # Fixed provider names, verified TLS, no redirects or proxies. Refuse any
        # private result before the request as defense in depth for bad local DNS.
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
            raise ValueError("Provider address is not public.")
        return super().post(url, **(kwargs | {"allow_redirects": False}))


def send_message(client, config, payload):
    with NoRedirectSession() as session:
        raw = serialization.load_pem_private_key(config["private_key"].encode(), password=None)
        der = raw.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        return webpush(
            subscription_info={
                "endpoint": client["endpoint"],
                "keys": {"p256dh": client["p256dh"], "auth": client["auth"]},
            },
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=urlsafe_b64encode(der).decode().rstrip("="),
            vapid_claims={"sub": f"mailto:{config['contact']}"},
            timeout=(3, 3),
            ttl=3600,
            requests_session=session,
        )


def _send(path, client, config, payload):
    try:
        response = send_message(client, config, payload)
        return 200 <= response.status_code < 300
    except (WebPushException, requests.RequestException, ValueError, OSError) as error:
        if (
            isinstance(error, WebPushException)
            and error.response is not None
            and error.response.status_code in (404, 410)
        ):
            with connection(path) as db:
                db.execute(
                    "DELETE FROM push_clients WHERE owner_digest=? AND endpoint=?",
                    (client["owner_digest"], client["endpoint"]),
                )
        return False


def send_test(path, owner):
    digest = owner_digest(owner)
    now = int(time.time())
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        client = db.execute("SELECT * FROM push_clients WHERE owner_digest=?", (digest,)).fetchone()
        config = db.execute("SELECT * FROM push_settings WHERE id=1 AND enabled=1").fetchone()
        if not client or not config or client["next_test"] > now:
            return False
        db.execute("UPDATE push_clients SET next_test=? WHERE owner_digest=?", (now + 60, digest))
    return _send(path, client, config, {"title": "NoticeDeck test", "url": "/"})


def deliver_notice(path: Path, post_id: int) -> None:
    """Best effort; public short alert text only, never the full notice details."""
    with connection(path) as db:
        recipients = [
            row[0]
            for row in db.execute(
                "SELECT d.owner_digest FROM push_decks d JOIN posts p ON p.deck_id=d.deck_id "
                "WHERE p.id=? LIMIT ?",
                (post_id, MAX_CLIENTS),
            )
        ]
    for digest in recipients:
        with connection(path) as db:
            config = db.execute("SELECT * FROM push_settings WHERE id=1 AND enabled=1").fetchone()
            client = db.execute(
                "SELECT c.*,p.title AS alert_text,d.name AS deck_name "
                "FROM push_clients c JOIN push_decks s ON c.owner_digest=s.owner_digest "
                "JOIN posts p ON p.deck_id=s.deck_id JOIN decks d ON d.id=p.deck_id "
                "WHERE p.id=? AND c.owner_digest=? AND d.archived=0 AND d.password_hash IS NULL",
                (post_id, digest),
            ).fetchone()
        if config is None:
            return
        if client is not None:
            # Keep title as the short text for older workers still installed on a reader's device.
            _send(
                path,
                client,
                config,
                {"title": client["alert_text"], "deck": client["deck_name"], "url": f"/posts/{post_id}"},
            )
