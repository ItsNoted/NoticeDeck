"""NoticeDeck ASGI entry point."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .db import prepare_database
from .routes import admin, public
from .security import initialize_admin
from .settings import Settings

PACKAGE_DIR = Path(__file__).resolve().parent
CSP = (
    "default-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'; img-src 'self' data:"
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.db_path = prepare_database(settings.data_dir)
        initialize_admin(app.state.db_path, settings.data_dir)
        yield

    application = FastAPI(
        title="NoticeDeck",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    application.state.settings = settings
    application.state.templates = Jinja2Templates(directory=PACKAGE_DIR / "templates")
    application.mount(
        "/static", StaticFiles(directory=PACKAGE_DIR / "static", check_dir=False), name="static"
    )
    application.include_router(public.router)
    application.include_router(admin.router)

    @application.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith(("/login", "/admin", "/logout")):
            response.headers["Cache-Control"] = "no-store"
        return response

    return application


app = create_app()
