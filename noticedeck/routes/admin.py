"""Publisher login, first-run password rotation, and notice publishing."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .. import posts as notices
from ..branding import branding_context, safe_uploaded_logo, save_branding
from ..deck_security import change_protection
from ..flyers import deck_public_url, public_base_url, render_flyer
from ..push import deliver_notice, set_protected_mode
from ..scheduled import parse_schedule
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
from ..settings import MAX_TEAM_LOGO_BYTES, Settings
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


def _admin_access(request: Request):
    session = active_session(request)
    if session is None or session.stage == "anonymous":
        return session, _redirect("/login")
    if session.stage == "setup":
        if not _setup_required(request):
            destroy_session(request.app.state.db_path, session)
            return None, _redirect("/login")
        return session, _redirect("/admin/password")
    return session, None


def published_admin_url(deck_slug: str) -> str:
    return f"/admin/notices/{deck_slug}"


def _admin_grid(
    request: Request,
    csrf: str,
    *,
    status: int = 200,
    **context,
):
    decks = notices.list_decks(request.app.state.db_path, include_latest=True)
    default_deck = next(deck for deck in decks if deck["is_default"])
    fields = {
        "error": None,
        "renaming_deck": None,
        "draft_rename": "",
        "deleting_deck": None,
    }
    return render(
        request,
        "admin.html",
        status=status,
        decks=decks,
        default_deck=default_deck,
        flyers_available=True,
        csrf=csrf,
        **(fields | context),
    )


def _get_deck(request: Request, slug: str) -> dict:
    deck = notices.get_deck(request.app.state.db_path, slug)
    if deck is None:
        raise HTTPException(status_code=404, detail="Deck not found")
    return deck


def _composer(request: Request, csrf: str, deck: dict, *, status: int = 200, **context):
    fields = {"error": None, "draft_title": "", "draft_body": "", "draft_pinned": False}
    return render(
        request,
        "composer.html",
        status=status,
        deck=deck,
        csrf=csrf,
        published_url=published_admin_url(deck["slug"]),
        **(fields | context),
    )


def _site_settings(request: Request, csrf: str, *, error=None, draft=None):
    state = request.app.state
    name, logo_url = branding_context(state.db_path, state.settings, state.team_logo is not None)
    return render(
        request,
        "site_settings.html",
        status=400 if error else 200,
        csrf=csrf,
        current_site_name=name if draft is None else draft[:64],
        current_logo_url=logo_url,
        error=error,
        saved=request.query_params.get("saved") == "1",
    )


@router.get("/admin/settings")
def site_settings(request: Request):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    assert session is not None
    return _site_settings(request, session.csrf)


@router.post("/admin/settings")
async def update_site_settings(request: Request):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    assert session is not None
    # Enforce a total multipart bound, including chunked requests and discarded fields.
    data = bytearray()
    limit = MAX_TEAM_LOGO_BYTES + 16 * 1024
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            return _site_settings(
                request, session.csrf, error="Choose an image no larger than 512 KiB."
            )
        data.extend(chunk)

    async def receive():
        return {"type": "http.request", "body": bytes(data), "more_body": False}

    payload = Request(request.scope, receive)
    async with payload.form(max_files=1, max_fields=5) as form:
        csrf = form.get("csrf", "")
        _require_csrf(session, csrf if isinstance(csrf, str) else "")
        raw_name = form.get("site_name", "")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        upload = form.get("site_logo")
        remove = form.get("remove_logo") == "true"
        try:
            if not name:
                return _site_settings(request, session.csrf, error="Enter a site name.", draft="")
            name = Settings(team_name=name).team_name
        except ValueError:
            return _site_settings(
                request,
                session.csrf,
                error="Use up to 64 characters without control characters for the site name.",
                draft=name,
            )
        has_upload = isinstance(upload, UploadFile) and bool(upload.filename)
        if remove and has_upload:
            return _site_settings(
                request,
                session.csrf,
                error="Choose a new icon or remove the old one, not both.",
                draft=name,
            )
        icon = None
        if isinstance(upload, UploadFile) and has_upload:
            try:
                icon = await run_in_threadpool(
                    safe_uploaded_logo, await upload.read(MAX_TEAM_LOGO_BYTES + 1)
                )
            except ValueError as exc:
                return _site_settings(request, session.csrf, error=str(exc), draft=name)
        await run_in_threadpool(save_branding, request.app.state.db_path, name, icon, remove=remove)
    return _redirect("/admin/settings?saved=1")


@router.get("/admin")
def admin(
    request: Request,
    deck: Annotated[str | None, Query(max_length=200)] = None,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    assert session is not None
    if deck:
        selected = _get_deck(request, deck)
        target = published_admin_url(selected["slug"])
        return _redirect(f"{target}?page={page}" if page > 1 else target)
    return _admin_grid(request, session.csrf)


@router.get("/admin/notices")
def admin_notices(
    request: Request,
    deck: Annotated[str | None, Query(max_length=200)] = None,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    assert session is not None
    if deck:
        target = published_admin_url(_get_deck(request, deck)["slug"])
        return _redirect(f"{target}?page={page}" if page > 1 else target)
    return render(
        request,
        "admin_notice_index.html",
        decks=notices.list_decks(request.app.state.db_path, include_latest=True),
        csrf=session.csrf,
    )


@router.get("/admin/notices/{deck_slug}")
def admin_deck_notices(
    request: Request,
    deck_slug: str,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    assert session is not None
    selected = _get_deck(request, deck_slug)
    if selected["slug"] != deck_slug:
        target = published_admin_url(selected["slug"])
        return _redirect(f"{target}?page={page}" if page > 1 else target)
    published, has_more = notices.list_admin_posts(request.app.state.db_path, selected["id"], page)
    return render(
        request,
        "admin_notices.html",
        selected_deck=selected,
        published_posts=published,
        scheduled_posts=notices.list_scheduled_posts(request.app.state.db_path, selected["id"]),
        post_page=page,
        post_has_more=has_more,
        csrf=session.csrf,
    )


@router.get("/admin/new-deck")
def new_deck(request: Request):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    assert session is not None
    return render(request, "admin_new_deck.html", csrf=session.csrf)


@router.post("/admin/decks")
def create_deck(
    request: Request,
    name: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    _require_csrf(session, csrf)
    assert session is not None
    try:
        notices.create_deck(request.app.state.db_path, name, description)
    except ValueError as error:
        return render(
            request,
            "admin_new_deck.html",
            csrf=session.csrf,
            status=409 if isinstance(error, notices.DeckConflict) else 400,
            error=str(error),
            draft_name=name[: notices.MAX_DECK_NAME],
            draft_description=description[: notices.MAX_DECK_DESCRIPTION],
        )
    return _redirect("/admin")


@router.get("/admin/decks/{deck_slug}")
def compose(request: Request, deck_slug: str):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    assert session is not None
    deck = _get_deck(request, deck_slug)
    if deck["slug"] != deck_slug:
        return _redirect(f"/admin/decks/{deck['slug']}")
    return _composer(request, session.csrf, deck)


@router.get("/admin/decks/{deck_slug}/flyer.{file_type}")
def download_flyer(request: Request, deck_slug: str, file_type: str):
    _, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    media_type = {"pdf": "application/pdf", "png": "image/png"}.get(file_type)
    if media_type is None:
        raise HTTPException(status_code=404, detail="Flyer format not found")
    deck = _get_deck(request, deck_slug)
    settings = request.app.state.settings
    try:
        base = settings.public_url or public_base_url(str(request.base_url))
    except ValueError as error:
        raise HTTPException(
            status_code=400, detail="Configure a valid NoticeDeck public URL."
        ) from error
    url = deck_public_url(base, slug=deck["slug"], is_default=deck["is_default"])
    data = render_flyer(
        name=deck["name"], url=url, protected=deck["is_protected"], file_type=file_type
    )
    return Response(
        data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="noticedeck-{deck["slug"]}-flyer.{file_type}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/admin/decks/{deck_slug}/rename")
def rename_deck(
    request: Request,
    deck_slug: str,
    name: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    _require_csrf(session, csrf)
    assert session is not None
    deck = _get_deck(request, deck_slug)
    try:
        notices.rename_deck(request.app.state.db_path, deck_slug, name)
    except notices.DeckNotFound as error:
        raise HTTPException(status_code=404, detail="Deck not found") from error
    except ValueError as error:
        return _admin_grid(
            request,
            session.csrf,
            status=409 if isinstance(error, notices.DeckConflict) else 400,
            error=str(error),
            renaming_deck=deck["slug"],
            draft_rename=name[: notices.MAX_DECK_NAME],
        )
    return _redirect("/admin")


@router.post("/admin/decks/{deck_slug}/rss")
def configure_rss(
    request: Request,
    deck_slug: str,
    enabled: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    _require_csrf(session, csrf)
    assert session is not None
    deck = _get_deck(request, deck_slug)
    if enabled not in {"yes", "no"}:
        return _admin_grid(
            request,
            session.csrf,
            status=400,
            configuring_rss_deck=deck["slug"],
            rss_error="Choose whether to enable or disable this deck’s RSS feed.",
        )
    if not notices.set_rss_enabled(request.app.state.db_path, deck["id"], enabled == "yes"):
        raise HTTPException(status_code=404, detail="Deck not found")
    return _redirect("/admin")


@router.post("/admin/decks/{deck_slug}/protected-push")
def protected_push(
    request: Request,
    deck_slug: str,
    mode: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    _require_csrf(session, csrf)
    assert session is not None
    deck = _get_deck(request, deck_slug)
    try:
        saved = set_protected_mode(request.app.state.db_path, deck["id"], mode)
    except ValueError as error:
        return _admin_grid(
            request,
            session.csrf,
            status=400,
            configuring_push_deck=deck["slug"],
            protected_push_error=str(error),
        )
    if not saved:
        raise HTTPException(status_code=409, detail="This deck is no longer password protected.")
    return _redirect("/admin")


@router.post("/admin/decks/{deck_slug}/protection")
def protection(
    request: Request,
    deck_slug: str,
    action: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    confirm_public: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    _require_csrf(session, csrf)
    assert session is not None
    deck = _get_deck(request, deck_slug)
    error = None
    if action == "set":
        if (
            not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH
            or len(password.encode()) > MAX_PASSWORD_BYTES
            or not password.strip()
        ):
            error = "Use 10 to 256 characters, with at least one non-space character."
    elif action != "remove" or confirm_public != "yes":
        error = "Confirm that this deck and its notices should become public."
    if error is not None:
        return _admin_grid(
            request,
            session.csrf,
            status=400,
            protecting_deck=deck["slug"],
            protection_error=error,
        )
    changed = change_protection(
        request.app.state.db_path, deck["id"], password if action == "set" else None
    )
    if not changed:
        raise HTTPException(status_code=404, detail="Deck not found")
    return _redirect("/admin")


@router.post("/admin/decks/{deck_slug}/delete")
def delete_deck(
    request: Request,
    deck_slug: str,
    confirm_delete: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    _require_csrf(session, csrf)
    assert session is not None
    deck = _get_deck(request, deck_slug)
    if deck["is_default"]:
        return _admin_grid(
            request, session.csrf, status=400, error="The default deck can’t be deleted."
        )
    if confirm_delete != "yes":
        return _admin_grid(
            request,
            session.csrf,
            status=400,
            error="Confirm that this deck’s notices should move to the default deck.",
            deleting_deck=deck["slug"],
        )
    try:
        notices.delete_deck(request.app.state.db_path, deck_slug)
    except notices.DeckNotFound as error:
        raise HTTPException(status_code=404, detail="Deck not found") from error
    except notices.ProtectedDeck as error:
        return _admin_grid(request, session.csrf, status=400, error=str(error))
    return _redirect("/admin")


@router.post("/admin/posts")
def publish(
    request: Request,
    background_tasks: BackgroundTasks,
    title: Annotated[str, Form()] = "",
    body: Annotated[str, Form()] = "",
    link_url: Annotated[str, Form()] = "",
    link_label: Annotated[str, Form()] = "",
    pinned: Annotated[str, Form()] = "",
    delivery_mode: Annotated[str, Form()] = "",
    schedule_local: Annotated[str, Form()] = "",
    schedule_utc: Annotated[str, Form()] = "",
    csrf: Annotated[str, Form()] = "",
    deck_slug: Annotated[str | None, Form()] = None,
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    _require_csrf(session, csrf)
    assert session is not None
    path = request.app.state.db_path
    selected_slug = deck_slug if deck_slug is not None else "general"
    deck = _get_deck(request, selected_slug)
    title, body = title.strip(), body.strip()
    should_pin = pinned.lower() in {"on", "true", "1", "yes"}
    error_message = ""
    scheduled_at = None
    if not (1 <= len(title) <= 140 and len(body) <= 4000):
        error_message = (
            "Enter alert text (up to 140 characters). Details can be up to 4,000 characters."
        )
    else:
        try:
            link_url = notices.normalize_notice_link(link_url)
            link_label = notices.normalize_notice_link_label(link_label, link_url)
            notices.parse_notice_delivery(delivery_mode)
            scheduled_at = parse_schedule(schedule_local, schedule_utc)
        except ValueError as error:
            error_message = str(error)
    if error_message:
        return _composer(
            request,
            session.csrf,
            deck,
            status=400,
            error=error_message,
            draft_title=title[:140],
            draft_body=body[:4000],
            draft_link_url=link_url[: notices.MAX_NOTICE_LINK],
            draft_link_label=link_label,
            draft_pinned=should_pin,
            draft_schedule=schedule_local[:16],
            draft_send_push=delivery_mode != "deck",
        )
    try:
        post_id, delivery = notices.create_post_for_delivery(
            path,
            title,
            body,
            should_pin,
            selected_slug,
            link_url=link_url,
            link_label=link_label,
            scheduled_at=scheduled_at,
            send_push=delivery_mode != "deck",
        )
    except notices.DeckNotFound as error:
        raise HTTPException(status_code=404, detail="Deck not found") from error
    if delivery is not None:
        background_tasks.add_task(
            deliver_notice, path, post_id, delivery, request.app.state.settings
        )
    if scheduled_at is not None:
        return _redirect(published_admin_url(deck["slug"]) + "#scheduled")
    return _redirect(published_admin_url(deck["slug"]) if deck_slug is not None else "/admin")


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
