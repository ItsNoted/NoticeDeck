"""Publisher login, first-run password rotation, and notice publishing."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import posts as notices
from ..security import (
    COOKIE_NAME,
    DEFAULT_PASSWORD,
    DEFAULT_USERNAME,
    LOGIN_WINDOW,
    MAX_PASSWORD_BYTES,
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    destroy_session,
    get_admin,
    matches_setup_code,
    new_session,
    reserve_login_attempt,
    rotate_initial_password,
    valid_csrf,
    verify_password,
)
from .common import active_session, render, set_cookie

router = APIRouter(include_in_schema=False)


def _redirect(target: str):
    return RedirectResponse(target, status_code=303)


def _setup_required(request: Request) -> bool:
    return bool(get_admin(request.app.state.db_path)["must_change"])


def _require_csrf(session, candidate: str) -> None:
    if not valid_csrf(session, candidate):
        raise HTTPException(status_code=403, detail="Form expired. Reload the page and try again.")


def _password_response(request: Request, csrf: str, error: str | None = None):
    return render(request, "password.html", csrf=csrf, error=error, status=400 if error else 200)


@router.get("/login")
def login(request: Request):
    session = active_session(request)
    if session is not None and session.stage == "admin":
        return _redirect("/admin")
    if session is not None and session.stage == "setup" and _setup_required(request):
        return _redirect("/admin/password")
    setup_required = _setup_required(request)
    if session is not None and session.stage == "anonymous":
        return render(
            request, "login.html", csrf=session.csrf, error=None, setup_required=setup_required
        )
    session, token = new_session(request.app.state.db_path, "anonymous", session)
    response = render(
        request, "login.html", csrf=session.csrf, error=None, setup_required=setup_required
    )
    return set_cookie(request, response, session, token)


@router.post("/login")
def login_submit(
    request: Request,
    username: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    setup_code: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session = active_session(request)
    _require_csrf(session, csrf)
    assert session is not None
    if session.stage != "anonymous":
        return _redirect("/admin")
    path = request.app.state.db_path
    account = get_admin(path)
    setup_required = bool(account["must_change"])
    # Only use the peer address Uvicorn provides; don't trust forwarded headers here.
    source = request.client.host if request.client is not None else "unknown"
    if not reserve_login_attempt(path, source):
        response = render(
            request,
            "login.html",
            status=429,
            csrf=session.csrf,
            setup_required=setup_required,
            error="Too many attempts. Try again in five minutes.",
        )
        response.headers["Retry-After"] = str(LOGIN_WINDOW)
        return response
    code_valid = not setup_required or matches_setup_code(
        setup_code.strip(), account["setup_digest"]
    )
    password_valid = code_valid and verify_password(password, account["password_hash"])
    if username != DEFAULT_USERNAME or not password_valid:
        return render(
            request,
            "login.html",
            status=401,
            csrf=session.csrf,
            setup_required=setup_required,
            error="The sign-in details didn’t match.",
        )
    next_stage = "setup" if setup_required else "admin"
    new, token = new_session(path, next_stage, session)
    return set_cookie(
        request, _redirect("/admin/password" if setup_required else "/admin"), new, token
    )


@router.get("/admin/password")
def first_password(request: Request):
    session = active_session(request)
    if session is None or session.stage == "anonymous":
        return _redirect("/login")
    if session.stage != "setup" or not _setup_required(request):
        return _redirect("/admin")
    return _password_response(request, session.csrf)


@router.post("/admin/password")
def first_password_submit(
    request: Request,
    password: Annotated[str, Form()] = "",
    confirmation: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session = active_session(request)
    if session is None or session.stage == "anonymous":
        return _redirect("/login")
    if session.stage != "setup":
        return _redirect("/admin")
    _require_csrf(session, csrf)
    if (
        not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH
        or len(password.encode()) > MAX_PASSWORD_BYTES
    ):
        return _password_response(request, session.csrf, "Use 10 to 256 characters.")
    if password == DEFAULT_PASSWORD:
        return _password_response(request, session.csrf, "Choose a password other than NoticeDeck.")
    if password != confirmation:
        return _password_response(request, session.csrf, "The passwords don’t match.")
    path = request.app.state.db_path
    if not rotate_initial_password(path, request.app.state.settings.data_dir, session, password):
        return _redirect("/login")
    new, token = new_session(path, "admin")
    return set_cookie(request, _redirect("/admin"), new, token)


@router.get("/admin")
def admin(request: Request):
    session = active_session(request)
    if session is None or session.stage == "anonymous":
        return _redirect("/login")
    if session.stage == "setup":
        if not _setup_required(request):
            destroy_session(request.app.state.db_path, session)
            return _redirect("/login")
        return _redirect("/admin/password")
    return render(
        request,
        "admin.html",
        csrf=session.csrf,
        posts=notices.list_posts(request.app.state.db_path),
        error=None,
    )


@router.post("/admin/posts")
def publish(
    request: Request,
    title: Annotated[str, Form()] = "",
    body: Annotated[str, Form()] = "",
    pinned: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session = active_session(request)
    if session is None or session.stage == "anonymous":
        return _redirect("/login")
    if session.stage == "setup":
        return _redirect("/admin/password")
    _require_csrf(session, csrf)
    path = request.app.state.db_path
    title, body = title.strip(), body.strip()
    should_pin = pinned.lower() in {"on", "true", "1", "yes"}
    if not (1 <= len(title) <= 140 and 1 <= len(body) <= 4000):
        return render(
            request,
            "admin.html",
            status=400,
            csrf=session.csrf,
            posts=notices.list_posts(path),
            error="Add a title (up to 140 characters) and a notice (up to 4,000 characters).",
            draft_title=title[:140],
            draft_body=body[:4000],
            draft_pinned=should_pin,
        )
    notices.create_post(path, title, body, should_pin)
    return _redirect("/admin")


@router.post("/logout")
def logout(request: Request, csrf: Annotated[str, Form()] = ""):
    session = active_session(request)
    _require_csrf(session, csrf)
    assert session is not None
    destroy_session(request.app.state.db_path, session)
    response = _redirect("/")
    response.delete_cookie(
        COOKIE_NAME,
        path="/",
        secure=request.app.state.settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )
    return response
