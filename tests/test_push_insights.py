"""Push Insights test fixtures use fake transports and temporary databases only."""
import time
from base64 import urlsafe_b64encode
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from pywebpush import WebPushException

from noticedeck import posts, push, push_insights, scheduled
from noticedeck.app import create_app
from noticedeck.db import connection, prepare_database
from noticedeck.deck_security import change_protection
from noticedeck.security import COOKIE_NAME, new_session
from noticedeck.settings import Settings

ORIGIN = "https://notices.test"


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


def enroll(client, i, decks=(1,)):
    return json_post(
        client, "/push/preferences", owner=chr(97+i)*43, decks=list(decks),
        subscription=subscription(f"nd-fixture-{i}"),
    )


def report(path, page=1):
    decks, notices, _, _ = push_insights.report(path, page)
    return ({deck["name"]: deck["subscriptions"] for deck in decks},
            {notice["title"]: notice for notice in notices})


def test_admin_immediate_outcomes_and_no_push(board, monkeypatch):
    client, path = board
    assert client.get("/admin/push/insights").headers["location"] == "/login"
    assert client.get("/push/insights").status_code == 404
    push.configure(path, "board@example.org", True)
    team = posts.get_deck(path, posts.create_deck(path, "Team"))
    closed = posts.get_deck(path, posts.create_deck(path, "Closed"))
    change_protection(path, closed["id"], "fixture secure password")
    for i in range(3):
        assert enroll(client, i, (1, team["id"]) if i==0 else (1,)).status_code == 200
    assert report(path)[0] == {"General": 3, "Closed": 0, "Team": 1}
    posts.create_post(path, "Imported before tracking", "", False)
    seen = {}

    def fake(browser, config, payload):
        i = int(browser["endpoint"].rsplit("-", 1)[1])
        seen.setdefault(i, []).append(payload)
        if i == 1:
            response = requests.Response()
            response.status_code = 410
            raise WebPushException("fixture expiry", response=response)
        if i == 2:
            raise requests.Timeout("fixture timeout")
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(push, "send_message", fake)
    csrf = publisher(client, path)
    data = {"csrf": csrf, "deck_slug": "general", "body": "Message"}
    assert client.post("/admin/posts", data=data | {"title":"With push","delivery_mode":"push"}).status_code == 303
    assert client.post("/admin/posts", data=data | {"title":"Deck only","delivery_mode":"deck"}).status_code == 303
    assert sorted(seen)==[0,1,2] and len({s[0]["tap"] for s in seen.values()})==3
    decks, notices = report(path)
    assert decks == {"General": 2, "Closed": 0, "Team": 1}
    sent = notices["With push"]
    assert [sent[k] for k in ("attempts","accepted","expired","failed","unresolved","taps")] == [3,1,1,1,0,0]
    assert notices["Imported before tracking"]["attempts"] is None
    assert notices["Deck only"]["attempts"] is None and not notices["Deck only"]["send_push"]
    response = client.get("/admin/push/insights")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert all(s in response.text for s in ("Active push subscriptions", "not unique people", "Not tracked",
                                            "Posted without push", "browser reports", "not as read receipts"))
    assert all(value not in response.text for value in ("nd-fixture", "board@example.org", seen[0][0]["tap"]))
    assert json_post(client, "/admin/push/test", owner="a"*43, csrf=csrf).json()["accepted"]
    assert "tap" not in seen[0][-1] and report(path)[1]["With push"]["attempts"]==3


def test_same_origin_receipts_expire_and_cannot_replay(board, monkeypatch):
    client,path=board
    push.configure(path,"board@example.org",True)
    assert enroll(client,0).status_code==200
    sent=[]
    monkeypatch.setattr(push,"send_message",lambda *args: sent.append(args[-1]) or SimpleNamespace(status_code=201))
    csrf=publisher(client,path)
    assert client.post("/admin/posts",data={"csrf":csrf,"title":"Tap notice","deck_slug":"general"}).status_code==303
    token=sent[0]["tap"]
    assert client.post("/push/tap",headers={"Origin":"https://wrong.test"},json={"token":token}).status_code==403
    assert client.post("/push/tap",headers={"Origin":ORIGIN},json={"token":token,"owner":"can't add identity"}).status_code==400
    assert client.post("/push/tap",headers={"Origin":ORIGIN,"Content-Type":"application/json"},content="x"*321).status_code==413
    spoof=token[:-1]+("0" if token[-1]!="0" else "1")
    assert json_post(client,"/push/tap",token=spoof).status_code==204
    assert report(path)[1]["Tap notice"]["taps"]==0
    def record(_):
        return push_insights.record_tap(path, token)
    with ThreadPoolExecutor(8) as executor:
        assert sum(executor.map(record,range(16)))==1
    assert json_post(client,"/push/tap",token=token).status_code==204
    assert report(path)[1]["Tap notice"]["taps"]==1
    ident=int(token.split(".")[0]); now=int(time.time())
    key=push.settings(path)["private_key"]
    expired=push_insights.issue_tap_token(ident,key,now=now-push_insights.TAP_TTL)
    assert not push_insights.record_tap(path,expired,now=now)
    assert not push_insights.record_tap(path,token,now=now+push_insights.TAP_TTL+1)
    with connection(path) as db:
        assert [r[1] for r in db.execute("PRAGMA table_info(notice_push_tap_replays)")]==["digest","expires_at"]
        assert db.execute("SELECT digest FROM notice_push_tap_replays").fetchone()[0]!=token
    assert not push_insights.record_tap(path, push_insights.issue_tap_token(ident+1,key),now=now)


def test_scheduled_and_deck_only_are_distinct(board, monkeypatch):
    client,path=board
    push.configure(path,"board@example.org",True)
    assert enroll(client,0).status_code==200
    seen=[]
    monkeypatch.setattr(push,"send_message",lambda *args: seen.append(args[-1]) or SimpleNamespace(status_code=201))
    publisher(client,path)
    due=int(time.time())+600
    posts.create_post_for_delivery(path,"Go live later","",False,"general",scheduled_at=due,send_push=True)
    posts.create_post_for_delivery(path,"Quiet schedule","",False,"general",scheduled_at=due,send_push=False)
    view=client.get("/admin/push/insights").text
    assert "Scheduled · push requested" in view and "Scheduled · no push" in view
    assert not scheduled.publish_next(path,Settings(),now=due-1)
    assert scheduled.publish_next(path,Settings(),now=due) and scheduled.publish_next(path,Settings(),now=due)
    assert not scheduled.publish_next(path,Settings(),now=due)
    assert len(seen)==1
    notices=report(path)[1]
    assert notices["Go live later"]["accepted"]==1
    assert notices["Quiet schedule"]["attempts"] is None


def test_existing_database_does_not_invent_histories(tmp_path):
    path=prepare_database(tmp_path)
    posts.create_post(path,"Legacy","",False)
    with connection(path) as db:
        db.executescript("DROP TABLE notice_push_totals; DROP TABLE notice_push_tap_replays;")
    assert prepare_database(tmp_path)==prepare_database(tmp_path)==path
    assert report(path)[1]["Legacy"]["attempts"] is None
    later,identity=posts.create_post_for_delivery(path,"Tracked zero","",False,"general")
    push.deliver_notice(path,later,identity)
    assert report(path)[1]["Tracked zero"]["attempts"]==0
    assert push_insights.begin_attempt(path,later)
    assert report(path)[1]["Tracked zero"]["unresolved"]==1
