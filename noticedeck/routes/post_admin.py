"""Authenticated management of published notices."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request

from .. import posts
from ..scheduled import parse_schedule
from .admin import _admin_access, _get_deck, _redirect, _require_csrf, published_admin_url
from .common import render

router = APIRouter(include_in_schema=False)
EDIT_PATH = "/admin/decks/{deck_slug}/posts/{post_id}/edit"
DELETE_PATH = "/admin/decks/{deck_slug}/posts/{post_id}/delete"


def _get_post(request: Request, deck_slug: str, post_id: int):
    deck = _get_deck(request, deck_slug)
    post = posts.get_deck_post(request.app.state.db_path, deck["id"], post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="Notice not found")
    return deck, post


def _edit_form(request: Request, csrf: str, deck: dict, post: dict, error: str = ""):
    return render(
        request,
        "edit_notice.html",
        csrf=csrf,
        deck=deck,
        published_url=published_admin_url(deck["slug"]),
        post=post,
        error=error,
        status=400 if error else 200,
    )


@router.get(EDIT_PATH)
def edit_notice(request: Request, deck_slug: str, post_id: int):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    assert session is not None
    deck, post = _get_post(request, deck_slug, post_id)
    return _edit_form(request, session.csrf, deck, post)


@router.post(EDIT_PATH)
def save_notice(
    request: Request,
    deck_slug: str,
    post_id: int,
    title: Annotated[str, Form()] = "",
    body: Annotated[str, Form()] = "",
    link_url: Annotated[str, Form()] = "",
    link_label: Annotated[str, Form()] = "",
    pinned: Annotated[str, Form()] = "",
    delivery_mode: Annotated[str, Form()] = "",
    schedule_local: Annotated[str, Form()] = "",
    schedule_utc: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    _require_csrf(session, csrf)
    assert session is not None
    deck, post = _get_post(request, deck_slug, post_id)
    title, body = title.strip(), body.strip()
    pin = pinned.lower() in {"on", "true", "1", "yes"}
    error_message = ""
    scheduled_at = None
    send_push = None
    if not (1 <= len(title) <= 140 and len(body) <= 4000):
        error_message = (
            "Enter alert text (up to 140 characters). Details can be up to 4,000 characters."
        )
    else:
        try:
            link_url = posts.normalize_notice_link(link_url)
            link_label = posts.normalize_notice_link_label(link_label, link_url)
            if post["scheduled_at"] is not None:
                scheduled_at = parse_schedule(schedule_local, schedule_utc, required=True)
                send_push = posts.parse_notice_delivery(delivery_mode)
            elif schedule_local or schedule_utc or delivery_mode:
                raise ValueError("A published notice’s schedule or delivery cannot be changed.")
        except ValueError as error:
            error_message = str(error)
    if error_message:
        return _edit_form(
            request,
            session.csrf,
            deck,
            post
            | {
                "title": title[:140],
                "body": body[:4000],
                "link_url": link_url[: posts.MAX_NOTICE_LINK],
                "link_label": link_label,
                "pinned": pin,
                "draft_schedule": schedule_local[:16],
                "send_push": delivery_mode != "deck" if delivery_mode else post["send_push"],
            },
            error_message,
        )
    if not posts.update_deck_post(
        request.app.state.db_path,
        deck["id"],
        post_id,
        title,
        body,
        pin,
        link_url=link_url,
        link_label=link_label,
        scheduled_at=scheduled_at,
        send_push=send_push,
    ):
        raise HTTPException(status_code=404, detail="Notice not found")
    return _redirect(published_admin_url(deck["slug"]) + ("#scheduled" if scheduled_at else ""))


@router.post(DELETE_PATH)
def delete_notice(
    request: Request,
    deck_slug: str,
    post_id: int,
    confirm_delete: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    _require_csrf(session, csrf)
    assert session is not None
    deck, post = _get_post(request, deck_slug, post_id)
    if confirm_delete != "yes":
        return _edit_form(
            request, session.csrf, deck, post, "Confirm that this notice should be deleted."
        )
    if not posts.delete_deck_post(request.app.state.db_path, deck["id"], post_id):
        raise HTTPException(status_code=404, detail="Notice not found")
    return _redirect(published_admin_url(deck["slug"]))
