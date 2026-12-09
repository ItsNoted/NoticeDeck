"""Authenticated management of published notices."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request

from .. import posts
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
    pinned: Annotated[str, Form()] = "",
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
    if not (1 <= len(title) <= 140 and len(body) <= 4000):
        return _edit_form(
            request,
            session.csrf,
            deck,
            post | {"title": title[:140], "body": body[:4000], "pinned": pin},
            "Enter alert text (up to 140 characters). Details can be up to 4,000 characters.",
        )
    if not posts.update_deck_post(request.app.state.db_path, deck["id"], post_id, title, body, pin):
        raise HTTPException(status_code=404, detail="Notice not found")
    return _redirect(published_admin_url(deck["slug"]))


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
