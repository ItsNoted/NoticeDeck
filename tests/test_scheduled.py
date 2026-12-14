import time
from base64 import urlsafe_b64encode
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from noticedeck import posts, push, scheduled
from noticedeck.app import create_app
from noticedeck.db import prepare_database
from noticedeck.deck_security import change_protection
from noticedeck.security import COOKIE_NAME, new_session
from noticedeck.settings import Settings

ORIGIN = "https://notices.test"


def subscribe(client):
    public_key = (
        ec.generate_private_key(ec.SECP256R1())
        .public_key()
        .public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )
    return client.post(
        "/push/preferences",
        headers={"Origin": ORIGIN},
        json={
            "owner": "a" * 43,
            "decks": [1],
            "subscription": {
                "endpoint": "https://fcm.googleapis.com/fcm/send/scheduled-fixture",
                "keys": {
                    "p256dh": urlsafe_b64encode(public_key).decode().rstrip("="),
                    "auth": urlsafe_b64encode(bytes(range(16))).decode().rstrip("="),
                },
            },
        },
    )


def publisher(client, path):
    session, token = new_session(path, "admin")
    client.cookies.set(COOKIE_NAME, token)
    return session.csrf


@pytest.fixture
def board(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
        yield client, app.state.db_path


def fields(minutes, *, offset=0):
    utc = (datetime.now(UTC) + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
    return {
        "schedule_local": (utc + timedelta(hours=offset)).strftime("%Y-%m-%dT%H:%M"),
        "schedule_utc": utc.strftime("%Y-%m-%dT%H:%M:00.000Z"),
    }, int(utc.timestamp())


def test_scheduled_notice_stays_private_then_publishes_and_alerts_once(board, monkeypatch):
    client, path = board
    push.configure(path, "test@example.org", True)
    assert subscribe(client).status_code == 200
    sent = []
    monkeypatch.setattr(
        push,
        "send_message",
        lambda _, _config, data: sent.append(data) or SimpleNamespace(status_code=201),
    )
    csrf = publisher(client, path)
    original = posts.create_post(path, "Already pinned", "", True)
    date, due = fields(5, offset=-5)
    assert 'type="datetime-local"' in client.get("/admin/decks/general").text
    form = {"csrf": csrf, "deck_slug": "general", "title": "Scheduled alert", "pinned": "true"}
    response = client.post("/admin/posts", data=form | date)
    assert response.headers["location"] == "/admin/notices/general#scheduled"
    assert "Scheduled alert" in client.get("/admin/notices/general").text
    pending = posts.list_scheduled_posts(path, 1)[0]
    assert pending["pinned"] and pending["scheduled_at"]
    assert "Scheduled alert" not in client.get("/").text
    assert "Scheduled alert" not in client.get("/rss.xml").text
    assert client.get(f"/posts/{pending['id']}").status_code == 404
    assert posts.list_decks(path, include_latest=True)[0]["notice_count"] == 1
    assert posts.get_post(path, original)["pinned"]
    assert not scheduled.publish_next(path, Settings(), now=due - 1)
    assert not sent
    with ThreadPoolExecutor(2) as executor:
        results = list(
            executor.map(lambda _: scheduled.publish_next(path, Settings(), now=due), range(2))
        )
    assert sorted(results) == [False, True]
    assert [x["title"] for x in sent] == ["Scheduled alert"]
    assert sent[0]["url"] == f"/posts/{pending['id']}"
    assert "Scheduled alert" in client.get("/").text
    assert "Scheduled alert" in client.get("/rss.xml").text
    assert client.get(f"/posts/{pending['id']}").status_code == 200
    assert posts.list_posts(path)[0]["id"] == pending["id"]
    assert not posts.get_post(path, original)["pinned"]


def test_schedule_edit_cancel_and_validation(board):
    client, path = board
    csrf = publisher(client, path)
    date, first = fields(5)
    later, second = fields(10)
    form = {"csrf": csrf, "title": "To be canceled", "deck_slug": "general"}
    assert (
        client.post(
            "/admin/posts", data=form | {"schedule_local": date["schedule_local"]}
        ).status_code
        == 400
    )
    assert client.post("/admin/posts", data=form | fields(-5)[0]).status_code == 400
    assert client.post("/admin/posts", data=form | date | {"csrf": ""}).status_code == 403
    assert not posts.list_posts(path)
    assert client.post("/admin/posts", data=form | date).status_code == 303
    item = posts.list_scheduled_posts(path, 1)[0]
    base = f"/admin/decks/general/posts/{item['id']}"
    assert "Edit scheduled notice" in client.get(base + "/edit").text
    assert client.post(base + "/edit", data=form).status_code == 400
    assert client.post(base + "/edit", data=form | later).status_code == 303
    assert not scheduled.publish_next(path, Settings(), now=first)
    assert (
        client.post(base + "/delete", data={"csrf": csrf, "confirm_delete": "yes"}).status_code
        == 303
    )
    assert not scheduled.publish_next(path, Settings(), now=second)
    assert not posts.list_scheduled_posts(path, 1)


def test_worker_publishes_overdue_notice_after_restart(tmp_path, monkeypatch):
    path = prepare_database(tmp_path)
    notice, identity = posts.create_post_for_delivery(
        path, "Overdue notice", "", False, "general", scheduled_at=int(time.time()) - 5
    )
    assert identity is None and posts.get_post(path, notice) is None
    calls = []
    monkeypatch.setattr(scheduled, "deliver_notice", lambda *args: calls.append(args))
    settings = Settings(data_dir=tmp_path)
    for _ in range(2):
        with TestClient(create_app(settings)) as client:
            end = time.monotonic() + 5
            while client.get(f"/posts/{notice}").status_code != 200 or not calls:
                assert time.monotonic() < end
                time.sleep(0.05)
    assert len(calls) == 1
    assert posts.get_post(path, notice)["scheduled_at"] is None


def test_protected_policy_is_evaluated_when_due(board, monkeypatch):
    _, path = board
    _, due = fields(5)
    notice, identity = posts.create_post_for_delivery(
        path, "Keep private", "", False, "general", scheduled_at=due
    )
    assert identity is None
    change_protection(path, 1, "Synthetic protected deck")
    calls = []
    monkeypatch.setattr(scheduled, "deliver_notice", lambda *args: calls.append(args))
    assert scheduled.publish_next(path, Settings(), now=due)
    assert not calls
    assert posts.get_post(path, notice)["title"] == "Keep private"


def test_immediate_notice_can_skip_push_without_changing_the_default(board, monkeypatch):
    client, path = board
    push.configure(path, "test@example.org", True)
    assert subscribe(client).status_code == 200
    sent = []
    monkeypatch.setattr(
        push,
        "send_message",
        lambda _, _config, data: sent.append(data) or SimpleNamespace(status_code=201),
    )
    csrf = publisher(client, path)
    form = {"csrf": csrf, "deck_slug": "general"}
    page = client.get("/admin/decks/general").text
    assert 'name="delivery_mode" value="push" checked' in page
    assert (
        client.post("/admin/posts", data=form | {"title": "", "delivery_mode": "deck"}).status_code
        == 400
    )
    assert (
        'name="delivery_mode" value="deck" checked'
        in client.post("/admin/posts", data=form | {"title": "", "delivery_mode": "deck"}).text
    )
    assert (
        client.post(
            "/admin/posts", data=form | {"title": "Invalid preference", "delivery_mode": "unknown"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/admin/posts", data=form | {"title": "On the deck only", "delivery_mode": "deck"}
        ).status_code
        == 303
    )
    assert "On the deck only" in client.get("/").text
    assert not sent
    draft = posts.list_posts(path)[0]
    # A stale or unintended delivery call must still honor the persisted choice.
    push.deliver_notice(path, draft["id"], (1, 0))
    assert not sent
    assert client.post("/admin/posts", data=form | {"title": "Default alert"}).status_code == 303
    assert [x["title"] for x in sent] == ["Default alert"]


def test_scheduled_deck_only_preference_survives_restart_and_can_be_edited(board, monkeypatch):
    client, path = board
    csrf = publisher(client, path)
    date, due = fields(5)
    form = {"csrf": csrf, "deck_slug": "general"}
    assert (
        client.post(
            "/admin/posts",
            data=form | date | {"title": "Silent scheduled", "delivery_mode": "deck"},
        ).status_code
        == 303
    )
    assert (
        client.post(
            "/admin/posts", data=form | date | {"title": "Made silent before publication"}
        ).status_code
        == 303
    )
    silent, edited = posts.list_scheduled_posts(path, 1)
    assert not silent["send_push"] and edited["send_push"]
    edit = f"/admin/decks/general/posts/{edited['id']}/edit"
    assert 'name="delivery_mode" value="push" checked' in client.get(edit).text
    assert (
        client.post(
            edit, data=form | date | {"title": edited["title"], "delivery_mode": "deck"}
        ).status_code
        == 303
    )
    assert 'name="delivery_mode" value="deck" checked' in client.get(edit).text
    assert "Deck only" in client.get("/admin/notices/general").text
    assert (
        client.post(
            "/admin/posts", data=form | date | {"title": "Alert at publication"}
        ).status_code
        == 303
    )
    prepare_database(path.parent)
    calls = []
    monkeypatch.setattr(
        scheduled, "deliver_notice", lambda _, post_id, *rest: calls.append(post_id)
    )
    for _ in range(3):
        assert scheduled.publish_next(path, Settings(), now=due)
    assert not scheduled.publish_next(path, Settings(), now=due)
    public = client.get("/").text
    assert "Silent scheduled" in public and edited["title"] in public
    assert len(calls) == 1 and posts.get_post(path, calls[0])["title"] == "Alert at publication"
