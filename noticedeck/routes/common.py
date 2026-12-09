"""Small shared helpers for HTML route handlers."""

from fastapi import Request

from ..branding import branding_context
from ..security import COOKIE_NAME, SESSION_LIFETIMES, Session, get_session


def active_session(request: Request) -> Session | None:
    return get_session(request.app.state.db_path, request.cookies.get(COOKIE_NAME))


def render(request: Request, name: str, *, status: int = 200, **context):
    state = request.app.state
    team_name, team_logo_url = branding_context(
        state.db_path, state.settings, state.team_logo is not None
    )
    return state.templates.TemplateResponse(
        request=request,
        name=name,
        context={
            "site_name": "NoticeDeck",
            "team_name": team_name,
            "team_logo_url": team_logo_url,
            **context,
        },
        status_code=status,
    )


def set_cookie(request: Request, response, session: Session, token: str):
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_LIFETIMES[session.stage],
        httponly=True,
        secure=request.app.state.settings.cookie_secure,
        samesite="strict",
        path="/",
    )
    return response
