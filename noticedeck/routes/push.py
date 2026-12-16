"""Administrator and same-origin, account-free Web Push endpoints."""

from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Form, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import push, push_insights
from ..branding import branding_context, site_logo
from ..pwa_icons import ICON_SIZES, MANIFEST_ICON_SIZES, icon_url, png_icon
from .admin import _admin_access, _require_csrf
from .common import render

router = APIRouter(include_in_schema=False)
STATIC = Path(__file__).resolve().parent.parent / "static"


class PushKeys(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    p256dh: str = Field(max_length=88)
    auth: str = Field(max_length=24)


class Subscription(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    endpoint: str = Field(max_length=2048)
    keys: PushKeys
    expirationTime: int | None = None


class PreferenceForm(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    owner: str = Field(max_length=43)
    decks: list[int] | None = Field(default=None, max_length=push.MAX_DECKS)
    subscription: Subscription | None = None
    clear_all: bool = False


class TestForm(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    owner: str = Field(max_length=43)
    csrf: str = Field(max_length=80)


class TapForm(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    token: str = Field(max_length=130)


def _check_origin(request):
    # The browser supplies Origin even when HTTPS terminates at a reverse proxy
    # and the upstream connection is plain HTTP. Compare the preserved authority
    # without trusting arbitrary X-Forwarded headers for this permission check.
    address = urlsplit(str(request.url))
    raw_origin = request.headers.get("origin", "")
    try:
        origin = urlsplit(raw_origin)
        same_host = origin.netloc.lower() == address.netloc.lower()
        secure = origin.scheme == "https" or (
            origin.scheme == "http" and address.hostname in {"localhost", "127.0.0.1", "::1"}
        )
        valid = (
            secure
            and same_host
            and origin.username is None
            and origin.password is None
            and raw_origin == f"{origin.scheme}://{origin.netloc}"
        )
    except ValueError:
        valid = False
    if (
        not valid
        or request.headers.get("content-type", "").lower().split(";")[0] != "application/json"
    ):
        raise HTTPException(403, "Use this board’s HTTPS address.")


async def _limited_json(request, model, *, limit=8192, error_message="Invalid browser subscription."):
    _check_origin(request)
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > limit:
            raise HTTPException(413, "Request is too large.")
        payload.extend(chunk)
    try:
        return model.model_validate_json(payload)
    except ValidationError:
        raise HTTPException(400, error_message) from None


def _page(request, session, error=None):
    config = push.settings(request.app.state.db_path)
    return render(
        request,
        "push.html",
        csrf=session.csrf,
        configured=config is not None,
        enabled=bool(config and config["enabled"]),
        contact=config["contact"] if config else "",
        error=error,
        status=400 if error else 200,
    )


@router.get("/admin/push/insights")
def admin_push_insights(request: Request, page: Annotated[int, Query(ge=1, le=100000)] = 1):
    _, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    decks, notices, has_next, enabled = push_insights.report(request.app.state.db_path, page)
    result = render(request, "push_insights.html", decks=decks, notices=notices, enabled=enabled,
                    page=page, has_next=has_next)
    result.headers["Cache-Control"] = "private, no-store"
    return result


@router.post("/push/tap")
async def push_tap(request: Request):
    from starlette.concurrency import run_in_threadpool

    form = await _limited_json(request, TapForm, limit=320, error_message="Invalid receipt.")
    await run_in_threadpool(push_insights.record_tap, request.app.state.db_path, form.token)
    # No receipt validity oracle or identifier exposed.
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/admin/push")
def admin_push(request: Request):
    session, redirect = _admin_access(request)
    return redirect if redirect is not None else _page(request, session)


@router.post("/admin/push")
def configure_push(
    request: Request,
    csrf: Annotated[str, Form()] = "",
    contact: Annotated[str, Form()] = "",
    enabled: Annotated[str, Form()] = "",
):
    session, redirect = _admin_access(request)
    if redirect is not None:
        return redirect
    _require_csrf(session, csrf)
    if enabled not in {"yes", "no"}:
        return _page(request, session, "Choose whether to enable or pause delivery.")
    try:
        push.configure(request.app.state.db_path, contact, enabled == "yes")
    except ValueError as error:
        return _page(request, session, str(error))
    return RedirectResponse("/admin/push", status_code=303)


@router.post("/admin/push/test")
async def admin_push_test(request: Request):
    from starlette.concurrency import run_in_threadpool

    session, redirect = _admin_access(request)
    if redirect is not None:
        raise HTTPException(403, "Sign in to send a test.")
    form = await _limited_json(request, TestForm)
    _require_csrf(session, form.csrf)
    try:
        sent = await run_in_threadpool(push.send_test, request.app.state.db_path, form.owner)
    except ValueError:
        sent = False
    if not sent:
        raise HTTPException(400, "Subscribe this browser first, or wait a minute and retry.")
    return {"accepted": True}


@router.get("/push/config")
def push_config(request: Request):
    path = request.app.state.db_path
    config = push.settings(path)
    return JSONResponse(
        {
            "enabled": bool(config and config["enabled"]),
            "key": config["public_key"] if config and config["enabled"] else None,
            "decks": push.available_decks(path, request.cookies),
        },
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/push/preferences")
async def preferences(request: Request):
    from starlette.concurrency import run_in_threadpool

    payload = await _limited_json(request, PreferenceForm)
    path = request.app.state.db_path
    try:
        if payload.decks is not None:
            sub = payload.subscription
            values = (sub.endpoint, sub.keys.p256dh, sub.keys.auth) if sub is not None else None
            await run_in_threadpool(
                push.save_preferences, path, payload.owner, payload.decks, values,
                cookies=request.cookies, clear_all=payload.clear_all,
            )
        result = await run_in_threadpool(push.preferences_state, path, payload.owner, request.cookies)
        return JSONResponse(result, headers={"Cache-Control": "private, no-store"})
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.get("/manifest.webmanifest")
def manifest(request: Request):
    state = request.app.state
    name, logo_url = branding_context(state.db_path, state.settings, state.team_logo is not None)
    return JSONResponse(
        {
            "id": "/",
            "name": name,
            "short_name": name[:24],
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "background_color": "#151821",
            "theme_color": "#151821",
            "icons": [
                {
                    "src": icon_url(size, logo_url, state.team_logo),
                    "sizes": f"{size}x{size}",
                    "type": "image/png",
                }
                for size in MANIFEST_ICON_SIZES
            ],
        },
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/pwa-icons/{size}.png")
def pwa_icon(request: Request, size: int):
    if size not in ICON_SIZES:
        raise HTTPException(status_code=404)
    state = request.app.state
    logo = site_logo(state.db_path, state.team_logo)
    # The worker uses a fixed URL so it can't be redirected by push content.
    # Always refetch it so uploading or removing an icon affects future alerts.
    return Response(
        png_icon(size, logo[0] if logo else None),
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/sw.js")
def service_worker():
    return FileResponse(
        STATIC / "push-worker.js",
        media_type="text/javascript",
        headers={"Cache-Control": "no-store", "Service-Worker-Allowed": "/"},
    )
