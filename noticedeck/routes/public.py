"""Read-only public bulletin views and deck password entry."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from ..deck_security import GRANT_LIFETIME, get_grant, grant_cookie_name, unlock
from ..posts import get_deck_access, get_post, get_post_deck, list_decks, list_posts
from ..rss import render_rss
from ..security import LOGIN_WINDOW, new_session, valid_csrf
from .common import active_session, render, set_cookie

router = APIRouter()


def _access(request: Request, slug: str) -> tuple[dict, int]:
    result = get_deck_access(request.app.state.db_path, slug)
    if result is None:
        raise HTTPException(status_code=404, detail="Deck not found")
    return result


def _visitor_decks(request: Request) -> list[dict]:
    return [
        deck | {"description": ""} if deck["is_protected"] else deck
        for deck in list_decks(request.app.state.db_path)
    ]


def _locked(request: Request, deck: dict, version: int) -> bool:
    if not deck["is_protected"]:
        return False
    session = active_session(request)
    return not (
        (session is not None and session.stage == "admin")
        or get_grant(
            request.app.state.db_path,
            deck["id"],
            version,
            request.cookies.get(grant_cookie_name(deck["id"])),
        )
    )


def _unlock_page(request: Request, deck: dict, *, next_post_id=None, error=None, status: int = 200):
    session = active_session(request)
    token = None
    if session is None:
        session, token = new_session(request.app.state.db_path, "anonymous")
    safe_deck = deck | {"description": ""}
    response = render(
        request,
        "deck_unlock.html",
        deck=safe_deck,
        active_deck=safe_deck,
        decks=_visitor_decks(request),
        csrf=session.csrf,
        error=error,
        next_post_id=next_post_id,
        status=status,
    )
    return set_cookie(request, response, session, token) if token is not None else response


def _render_deck(request: Request, deck: dict, version: int):
    if _locked(request, deck, version):
        return _unlock_page(request, deck)
    return render(
        request,
        "feed.html",
        posts=list_posts(request.app.state.db_path, deck["id"], version=version),
        deck=deck,
        active_deck=deck,
        decks=_visitor_decks(request),
    )


@router.get("/", include_in_schema=False)
def feed(request: Request):
    return _render_deck(request, *_access(request, "general"))


@router.get("/decks/{deck_slug}", include_in_schema=False)
def deck_feed(request: Request, deck_slug: str):
    deck, version = _access(request, deck_slug)
    if deck["slug"] != deck_slug:
        return RedirectResponse(f"/decks/{deck['slug']}", status_code=301)
    return _render_deck(request, deck, version)


@router.post("/decks/{deck_slug}/unlock", include_in_schema=False)
def unlock_deck(
    request: Request,
    deck_slug: str,
    password: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
    next_post_id: Annotated[str, Form()] = "",
):
    deck, version = _access(request, deck_slug)
    if not valid_csrf(active_session(request), csrf):
        raise HTTPException(status_code=403, detail="Form expired. Reload the page and try again.")
    path = request.app.state.db_path
    post_id = None
    if next_post_id.isascii() and next_post_id.isdecimal() and len(next_post_id) <= 19:
        candidate = int(next_post_id)
        access = get_post_deck(path, candidate)
        if access is not None and access[0]["id"] == deck["id"]:
            post_id = candidate
    target = (
        f"/posts/{post_id}"
        if post_id
        else ("/" if deck["is_default"] else f"/decks/{deck['slug']}")
    )
    if not _locked(request, deck, version):
        return RedirectResponse(target, status_code=303)
    source = request.client.host if request.client is not None else "unknown"
    status, token = unlock(path, deck["id"], version, source, password)
    if token is None:
        error = {
            429: "Too many attempts. Try again in five minutes.",
            409: "This deck’s access changed. Reload and try again.",
            401: "That password didn’t match.",
        }[status]
        response = _unlock_page(request, deck, next_post_id=post_id, error=error, status=status)
        if status == 429:
            response.headers["Retry-After"] = str(LOGIN_WINDOW)
        return response
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(
        grant_cookie_name(deck["id"]),
        token,
        max_age=GRANT_LIFETIME,
        secure=request.app.state.settings.cookie_secure,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return response


def _rss_response(request: Request, deck: dict, version: int, *, feed_url: str, deck_url: str):
    posts = list_posts(request.app.state.db_path, deck["id"], newest_first=True, version=version)
    body = render_rss(
        deck,
        posts,
        feed_url=feed_url,
        deck_url=deck_url,
        item_url=lambda post_id: str(request.url_for("detail", post_id=post_id)),
    )
    return Response(body, media_type="application/rss+xml; charset=utf-8")


def _rss_deck(request: Request, slug: str) -> tuple[dict, int]:
    deck, version = _access(request, slug)
    if deck["is_protected"]:
        raise HTTPException(status_code=404, detail="Feed not found")
    return deck, version


@router.get("/rss.xml", include_in_schema=False)
def default_rss(request: Request):
    deck, version = _rss_deck(request, "general")
    return _rss_response(
        request,
        deck,
        version,
        feed_url=str(request.url_for("default_rss")),
        deck_url=str(request.url_for("feed")),
    )


@router.get("/decks/{deck_slug}/rss.xml", include_in_schema=False)
def deck_rss(request: Request, deck_slug: str):
    deck, version = _rss_deck(request, deck_slug)
    canonical_rss = request.url_for("deck_rss", deck_slug=deck["slug"])
    if deck["slug"] != deck_slug:
        return RedirectResponse(canonical_rss.path, status_code=301)
    return _rss_response(
        request,
        deck,
        version,
        feed_url=str(canonical_rss),
        deck_url=str(request.url_for("deck_feed", deck_slug=deck["slug"])),
    )


@router.get("/notifications", include_in_schema=False)
def notifications(request: Request):
    return render(
        request,
        "notifications.html",
        decks=[deck for deck in _visitor_decks(request) if not deck["is_protected"]],
    )


@router.get("/posts/{post_id}", include_in_schema=False)
def detail(request: Request, post_id: int):
    path = request.app.state.db_path
    access = get_post_deck(path, post_id)
    if access is not None:
        deck, version = access
        if _locked(request, deck, version):
            return _unlock_page(request, deck, next_post_id=post_id)
        post = get_post(path, post_id, access=(deck["id"], version))
        if post is not None:
            return render(
                request,
                "post.html",
                post=post,
                deck=deck,
                active_deck=deck,
                decks=_visitor_decks(request),
            )
    raise HTTPException(status_code=404, detail="Notice not found")
