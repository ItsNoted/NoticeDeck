"""NoticeDeck ASGI entry point."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import scheduled
from .assets import stylesheet_urls, versioned_urls
from .branding import site_logo
from .db import prepare_database
from .routes import admin, post_admin, public, push
from .security import initialize_admin
from .settings import Settings, read_team_logo

PACKAGE_DIR = Path(__file__).resolve().parent
CSP = (
    "default-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'; img-src 'self' data:"
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.team_logo = (
            read_team_logo(settings.team_logo_file) if settings.team_logo_file else None
        )
        app.state.db_path = prepare_database(settings.data_dir)
        initialize_admin(app.state.db_path, settings.data_dir)
        stop = asyncio.Event()
        worker = asyncio.create_task(scheduled.run(app.state.db_path, settings, stop))
        try:
            yield
        finally:
            stop.set()
            await worker

    application = FastAPI(
        title="NoticeDeck",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    application.state.settings = settings
    application.state.templates = Jinja2Templates(directory=PACKAGE_DIR / "templates")
    application.state.templates.env.globals["css_urls"] = stylesheet_urls(PACKAGE_DIR / "static")
    application.state.templates.env.globals["script_urls"] = versioned_urls(
        PACKAGE_DIR / "static", "*.js"
    )
    application.mount(
        "/static", StaticFiles(directory=PACKAGE_DIR / "static", check_dir=False), name="static"
    )
    application.include_router(public.router)
    application.include_router(admin.router)
    application.include_router(post_admin.router)
    application.include_router(push.router)

    @application.get("/team-logo", include_in_schema=False)
    def team_logo(request: Request) -> Response:
        logo = site_logo(request.app.state.db_path, request.app.state.team_logo)
        if logo is None:
            raise HTTPException(status_code=404)
        data, media_type = logo
        return Response(data, media_type=media_type, headers={"Cache-Control": "no-cache"})

    @application.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path in {"/", "/rss.xml", "/notifications"} or request.url.path.startswith(
            ("/login", "/admin", "/logout", "/decks", "/posts", "/push")
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    return application


app = create_app()
