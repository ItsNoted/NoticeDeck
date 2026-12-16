"""Push tests never contact a provider."""

from base64 import urlsafe_b64encode
from types import SimpleNamespace

import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from noticedeck import push
from noticedeck.app import create_app
from noticedeck.branding import save_branding
from noticedeck.deck_security import change_protection, grant_cookie_name, unlock
from noticedeck.posts import create_deck, create_post_for_delivery, get_deck, get_deck_access
from noticedeck.security import COOKIE_NAME, new_session
from noticedeck.settings import Settings

ORIGIN = "https://notices.test"
OWNER = "a" * 43
OTHER = "b" * 43
UNRELATED = "c" * 43


def subscription(name="one"):
    public = (
        ec.generate_private_key(ec.SECP256R1())
        .public_key()
        .public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )
    return {
        "endpoint": f"https://fcm.googleapis.com/fcm/send/{name}",
        "keys": {
            "p256dh": urlsafe_b64encode(public).decode().rstrip("="),
            "auth": urlsafe_b64encode(bytes(range(16))).decode().rstrip("="),
        },
        "expirationTime": None,
    }


@pytest.fixture
def board(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
        yield client, app.state.db_path


def json_post(client, path, **kwargs):
    return client.post(path, json=kwargs, headers={"Origin": ORIGIN})


def publisher(client, path):
    session, token = new_session(path, "admin")
    client.cookies.set(COOKIE_NAME, token)
    return session.csrf


def test_admin_configuration_and_pwa_resources(board):
    client, path = board
    assert client.get("/admin/push").headers["location"] == "/login"
    assert client.get("/push/config").json()["enabled"] is False
    token = publisher(client, path)
    assert "Not configured" in client.get("/admin/push").text
    assert (
        client.post("/admin/push", data={"contact": "a@example.org", "enabled": "yes"}).status_code
        == 403
    )
    assert (
        client.post(
            "/admin/push", data={"csrf": token, "contact": "invalid", "enabled": "yes"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/admin/push", data={"csrf": token, "contact": "a@example.org", "enabled": "yes"}
        ).status_code
        == 303
    )
    key = push.settings(path)["private_key"]
    assert key.startswith("-----BEGIN PRIVATE KEY-----")
    config = client.get("/push/config")
    assert config.json()["enabled"] is True and len(config.json()["key"]) == 87
    assert "a@example.org" not in config.text and "PRIVATE KEY" not in config.text
    assert "Delivery enabled" in client.get("/admin/push").text
    assert (
        client.post(
            "/admin/push", data={"csrf": token, "contact": "b@example.org", "enabled": "no"}
        ).status_code
        == 303
    )
    assert push.settings(path)["private_key"] == key
    assert client.get("/push/config").json()["enabled"] is False
    headers = client.get("/sw.js").headers
    assert headers["service-worker-allowed"] == "/" and headers["cache-control"] == "no-store"
    manifest = client.get("/manifest.webmanifest")
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    assert manifest.json()["start_url"] == "/"
    assert all(
        client.get(icon["src"]).content.startswith(b"\x89PNG") for icon in manifest.json()["icons"]
    )


def test_per_browser_opt_in_and_post_permalink(board, monkeypatch):
    client, path = board
    push.configure(path, "board@example.org", True)
    save_branding(path, "Skyraven High School", None)
    team = get_deck(path, create_deck(path, "Team"))
    private = get_deck(path, create_deck(path, "Private"))
    change_protection(path, private["id"], "Opening hours 123")
    assert "Private" not in client.get("/push/config").text
    assert (
        client.post(
            "/push/preferences",
            headers={"Origin": "https://unrelated.test"},
            json={"owner": OWNER, "decks": [1], "subscription": subscription()},
        ).status_code
        == 403
    )
    assert (
        json_post(
            client,
            "/push/preferences",
            owner=OWNER,
            decks=[private["id"]],
            subscription=subscription(),
        ).status_code
        == 400
    )
    first = subscription()
    assert json_post(
        client, "/push/preferences", owner=OWNER, decks=[1], subscription=first
    ).json() == {"decks": [1]}
    assert (
        json_post(
            client, "/push/preferences", owner=OTHER, decks=[1], subscription=first
        ).status_code
        == 400
    )
    assert json_post(client, "/push/preferences", owner=OTHER).json() == {"decks": []}
    assert (
        json_post(
            client,
            "/push/preferences",
            owner=OTHER,
            decks=[team["id"]],
            subscription=subscription("other"),
        ).status_code
        == 200
    )
    seen = []

    def send(browser, config, payload):
        seen.append((browser["endpoint"], payload))
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(push, "send_message", send)
    token = publisher(client, path)
    fields = {"title": "Sample title", "body": "Not in notification", "csrf": token}
    assert client.post("/admin/posts", data=fields | {"deck_slug": "general"}).status_code == 303
    assert [(url, {k: v for k, v in data.items() if k != "tap"}) for url, data in seen] == [(first["endpoint"], {
        "title": "Sample title", "site_name": "Skyraven High School", "url": "/posts/1",
    })]
    assert client.post("/admin/posts", data=fields | {"deck_slug": "team"}).status_code == 303
    assert (seen[-1][0], {k: v for k, v in seen[-1][1].items() if k != "tap"}) == (
        "https://fcm.googleapis.com/fcm/send/other",
        {"title": "Sample title", "site_name": "Skyraven High School", "url": "/posts/2"},
    )
    assert client.post("/admin/posts", data=fields | {"deck_slug": "private"}).status_code == 303
    assert len(seen) == 2 and all(push.push_insights.TOKEN.fullmatch(data["tap"]) for _, data in seen)
    assert json_post(client, "/admin/push/test", owner=UNRELATED, csrf=token).status_code == 400
    assert json_post(client, "/admin/push/test", owner=OWNER, csrf=token).json()["accepted"]
    assert seen[-1] == (first["endpoint"], {"title": "NoticeDeck test", "url": "/"})
    assert json_post(client, "/admin/push/test", owner=OWNER, csrf=token).status_code == 400
    change_protection(path, 1, "Example deck 456")
    assert json_post(client, "/push/preferences", owner=OWNER).json() == {"decks": []}
    assert json_post(client, "/push/preferences", owner=OTHER, decks=[]).json() == {"decks": []}


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/fcm/send/x",
        "https://192.168.1.5/a",
        "https://fcm.googleapis.com.evil.test/fcm/send/x",
        "https://fcm.googleapis.com@evil.test/fcm/send/x",
        "https://fcm.googleapis.com:8443/fcm/send/x",
        "https://fcm.googleapis.com/fcm/send/x?z",
        "https://fcm.googleapis.com/fcm/send/x#x",
        "https://fcm.googleapis.com/fcm/send/../x",
        "https://fcm.googleapis.com/fcm/send/%2F",
        "https://fcm.googleapis.com/fcm/send/x\n",
    ],
)
def test_unapproved_urls_are_rejected(endpoint):
    with pytest.raises(ValueError):
        push.check_endpoint(endpoint)


def test_actual_webpush_cryptography_without_network(board, monkeypatch):
    _, path = board
    push.configure(path, "board@example.org", True)
    sub = subscription()
    intercepted = {}

    def no_network(_session, url, **kwargs):
        intercepted.update(kwargs)
        result = requests.Response()
        result.status_code = 201
        result._content = b""
        return result

    monkeypatch.setattr(
        push.socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("8.8.8.8", 443))]
    )
    monkeypatch.setattr(requests.Session, "post", no_network)
    browser = {"endpoint": sub["endpoint"], **sub["keys"]}
    response = push.send_message(
        browser, push.settings(path), {"title": "offline fixture", "url": "/posts/12"}
    )
    assert response.status_code == 201
    assert intercepted["allow_redirects"] is False
    assert intercepted["headers"]["authorization"].startswith("vapid ")
    assert intercepted["headers"]["content-encoding"] == "aes128gcm"
    assert b"offline fixture" not in intercepted["data"]
    monkeypatch.setattr(
        push.socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("127.0.0.1", 443))]
    )
    with pytest.raises(ValueError, match="not public"):
        push.send_message(
            browser, push.settings(path), {"title": "offline fixture", "url": "/posts/12"}
        )


def test_queued_job_rechecks_protection_before_sending(board, monkeypatch):
    _, path = board
    push.configure(path, "board@example.org", True)
    sub = subscription()
    push.save_preferences(
        path, OWNER, [1], (sub["endpoint"], sub["keys"]["p256dh"], sub["keys"]["auth"])
    )
    post, delivery = create_post_for_delivery(path, "Old title", "Do not send", False, "general")
    change_protection(path, 1, "Example deck 456")
    monkeypatch.setattr(
        push, "send_message", lambda *args: pytest.fail("protected notice should not send")
    )
    push.deliver_notice(path, post, delivery)


def test_push_origin_accepts_https_through_proxy_but_not_plain_lan(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app, base_url="http://notices.test") as client:
        for origin, status in (
            ("https://notices.test", 200),
            ("http://notices.test", 403),
            ("https://somewhere.test", 403),
            ("https://user@notices.test", 403),
            ("https://notices.test/#", 403),
        ):
            assert (
                client.post(
                    "/push/preferences", headers={"Origin": origin}, json={"owner": OWNER}
                ).status_code
                == status
            )


@pytest.mark.parametrize("mode, alert", [("generic", "New notice"), ("message", "Closed early")])
def test_protected_mode_with_unlock_and_mocked_transport(board, monkeypatch, mode, alert):
    reader, path = board
    slug = create_deck(path, "Members Only")
    deck, _ = get_deck_access(path, slug)
    deck_id = deck["id"]
    password = "Fictional access phrase"
    push.configure(path, "board@example.org", True)
    change_protection(path, deck_id, password)
    app = reader.app
    seen = []
    monkeypatch.setattr(
        push, "send_message",
        lambda _, _config, data: seen.append(data) or SimpleNamespace(status_code=201),
    )
    sub = subscription()
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as admin:
        csrf = publisher(admin, path)
        route = f"/admin/decks/{slug}/protected-push"
        assert admin.post(route, data={"mode": mode}).status_code == 403
        assert "lock screens" in admin.get("/admin").text
        assert admin.post(route, data={"mode": "unknown", "csrf": csrf}).status_code == 400
        assert admin.post(route, data={"mode": mode, "csrf": csrf}).status_code == 303
        assert "Members Only" not in reader.get("/push/config").text
        assert json_post(
            reader, "/push/preferences", owner=OWNER, decks=[deck_id], subscription=sub,
        ).status_code == 400
        _, version = get_deck_access(path, slug)
        _, grant = unlock(path, deck_id, version, "fixture", password)
        reader.cookies.set(grant_cookie_name(deck_id), grant)
        config = reader.get("/push/config")
        assert "no-store" in config.headers["cache-control"]
        assert {"id": deck_id, "name": "Members Only"} in config.json()["decks"]
        assert json_post(
            reader, "/push/preferences", owner=OWNER, decks=[deck_id], subscription=sub,
        ).json() == {"decks": [deck_id]}
        assert admin.post("/admin/posts", data={
            "title": "Closed early", "body": "Private detail", "csrf": csrf, "deck_slug": slug,
        }).status_code == 303
        assert len(seen) == 1 and push.push_insights.TOKEN.fullmatch(seen[0]["tap"])
        assert {k: v for k, v in seen[0].items() if k != "tap"} == {"title": alert, "site_name": "NoticeDeck", "url": "/posts/1"}
        assert reader.get("/posts/1").status_code == 200
        assert "Private detail" in reader.get("/posts/1").text
        reader.cookies.delete(grant_cookie_name(deck_id))
        assert "Private detail" not in reader.get("/posts/1").text
        assert json_post(
            reader, "/push/preferences", owner=OWNER, decks=[1], subscription=sub,
        ).json() == {"decks": [1], "hasOtherSubscriptions": True}
        assert admin.post(route, data={"mode": "off", "csrf": csrf}).status_code == 303
        assert json_post(reader, "/push/preferences", owner=OWNER).json() == {"decks": [1]}


def test_protected_policy_changes_revoke_and_drop_queued_notice(board, monkeypatch):
    reader, path = board
    password = "Synthetic password"
    deck_id = 1
    push.configure(path, "board@example.org", True)
    change_protection(path, deck_id, password)
    push.set_protected_mode(path, deck_id, "message")
    sub = subscription()
    _, version = get_deck_access(path, "general")
    _, old = unlock(path, deck_id, version, "fixture", password)
    reader.cookies.set(grant_cookie_name(deck_id), old)
    assert json_post(
        reader, "/push/preferences", owner=OWNER, decks=[deck_id], subscription=sub,
    ).status_code == 200
    post, original = create_post_for_delivery(path, "Old title", "Body", False, "general")
    change_protection(path, deck_id, "Replacement password")
    assert json_post(reader, "/push/preferences", owner=OWNER).json() == {"decks": []}
    assert json_post(
        reader, "/push/preferences", owner=OWNER, decks=[deck_id], subscription=sub,
    ).status_code == 400
    change_protection(path, deck_id, None)
    assert json_post(
        reader, "/push/preferences", owner=OWNER, decks=[deck_id], subscription=sub,
    ).status_code == 200
    monkeypatch.setattr(push, "send_message", lambda *args: pytest.fail("stale policy sent"))
    push.deliver_notice(path, post, original)
    assert get_deck(path, "general")["protected_push"] == "off"


def test_apple_subscription_uses_native_title_without_losing_notice(board, monkeypatch):
    client, path = board
    push.configure(path, "board@example.org", True)
    save_branding(path, "Skyraven High School", None)
    sub = subscription()
    sub["endpoint"] = "https://web.push.apple.com/example-subscription"
    assert json_post(
        client, "/push/preferences", owner=OWNER, decks=[1], subscription=sub
    ).status_code == 200
    sent = []
    monkeypatch.setattr(
        push, "send_message",
        lambda _, _config, data: sent.append(data) or SimpleNamespace(status_code=201),
    )
    token = publisher(client, path)
    alert = "Friday Night Football: Skyravens vs. Timberwolves"
    assert client.post("/admin/posts", data={
        "title": alert, "body": "Not in the notification", "csrf": token,
    }).status_code == 303
    assert len(sent) == 1 and push.push_insights.TOKEN.fullmatch(sent[0]["tap"])
    assert {k: v for k, v in sent[0].items() if k != "tap"} == {"title": alert, "native_title": True, "url": "/posts/1"}
