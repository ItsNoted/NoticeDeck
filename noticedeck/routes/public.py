"""Read-only public bulletin views."""

from fastapi import APIRouter, HTTPException, Request

from ..posts import get_post, list_posts
from .common import render

router = APIRouter()


@router.get("/", include_in_schema=False)
def feed(request: Request):
    return render(request, "feed.html", posts=list_posts(request.app.state.db_path))


@router.get("/notifications", include_in_schema=False)
def notifications(request: Request):
    return render(request, "notifications.html")


@router.get("/posts/{post_id}", include_in_schema=False)
def detail(request: Request, post_id: int):
    post = get_post(request.app.state.db_path, post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="Notice not found")
    return render(request, "post.html", post=post)
