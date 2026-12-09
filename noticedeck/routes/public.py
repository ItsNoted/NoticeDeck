"""Read-only public bulletin views."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from ..posts import get_deck, get_post, list_decks, list_posts
from .common import render

router = APIRouter()


def _render_deck(request: Request, deck: dict):
    path = request.app.state.db_path
    return render(
        request,
        "feed.html",
        posts=list_posts(path, deck["id"]),
        deck=deck,
        active_deck=deck,
        decks=list_decks(path),
    )


@router.get("/", include_in_schema=False)
def feed(request: Request):
    path = request.app.state.db_path
    default_deck = get_deck(path, "general")
    assert default_deck is not None
    return _render_deck(request, default_deck)


@router.get("/decks/{deck_slug}", include_in_schema=False)
def deck_feed(request: Request, deck_slug: str):
    deck = get_deck(request.app.state.db_path, deck_slug)
    if deck is None:
        raise HTTPException(status_code=404, detail="Deck not found")
    if deck["slug"] != deck_slug:
        return RedirectResponse(
            f"/decks/{deck['slug']}", status_code=301, headers={"Cache-Control": "no-store"}
        )
    return _render_deck(request, deck)


@router.get("/notifications", include_in_schema=False)
def notifications(request: Request):
    return render(request, "notifications.html", decks=list_decks(request.app.state.db_path))


@router.get("/posts/{post_id}", include_in_schema=False)
def detail(request: Request, post_id: int):
    path = request.app.state.db_path
    post = get_post(path, post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="Notice not found")
    deck = get_deck(path, post["deck_slug"])
    return render(
        request, "post.html", post=post, deck=deck, active_deck=deck, decks=list_decks(path)
    )
