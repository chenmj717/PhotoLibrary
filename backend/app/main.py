"""PhotoLibrary FastAPI application.

Single-process entry: the same server exposes the API and, when the frontend
has been built, the production frontend from frontend/dist. API routers are
registered before the static mount so /api, /health and /docs keep working.
"""

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.albums import router as albums_router, smart_router as smart_albums_router
from app.api.auto_tagging import router as auto_tagging_router
from app.api.library import router as library_router
from app.api.locations import (
    locations_root_router,
    router as locations_router,
)
from app.api.logical_photos import router as logical_photos_router
from app.api.map import router as map_router
from app.api.photos import router as photos_router
from app.api.places import memories_router, router as places_router
from app.api.settings import router as settings_router
from app.api.tags import router as tags_router
from app.api.search import router as search_router
from app.api.duplicates import router as duplicates_router
from app.api.timeline import router as timeline_router
from app.api.trips import router as trips_router
from app.core.database import PROJECT_ROOT


FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


def create_app(*, frontend_dist: Optional[Path] = None) -> FastAPI:
    """Build the application; serve the built frontend when it exists."""
    dist = FRONTEND_DIST if frontend_dist is None else Path(frontend_dist)

    application = FastAPI(title="PhotoLibrary")
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["*"],
    )
    application.include_router(photos_router)
    application.include_router(logical_photos_router)
    application.include_router(locations_router)
    application.include_router(locations_root_router)
    application.include_router(library_router)
    application.include_router(places_router)
    application.include_router(memories_router)
    application.include_router(albums_router)
    application.include_router(smart_albums_router)
    application.include_router(trips_router)
    application.include_router(map_router)
    application.include_router(timeline_router)
    application.include_router(settings_router)
    application.include_router(tags_router)
    application.include_router(search_router)
    application.include_router(duplicates_router)
    application.include_router(auto_tagging_router)

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if (dist / "index.html").is_file():
        @application.middleware("http")
        async def add_static_cache_headers(request: Request, call_next):
            response = await call_next(request)
            path = request.url.path
            if path.startswith("/assets/"):
                # Vite asset names are content-addressed: cache successful
                # responses forever, but never cache a transient 404.
                if response.status_code == 200:
                    response.headers["Cache-Control"] = (
                        "public, max-age=31536000, immutable"
                    )
            elif path in {"/", "/index.html", "/favicon.svg"}:
                # index.html must be revalidated so a rebuild is picked up.
                response.headers["Cache-Control"] = "no-cache"
            return response

        application.mount(
            "/", StaticFiles(directory=str(dist), html=True), name="frontend"
        )
    else:

        @application.get("/")
        def frontend_not_built() -> JSONResponse:
            return JSONResponse(
                status_code=503,
                content={
                    "detail": "前端尚未构建：cd frontend && npm run build"
                    "（或使用 scripts/run_app.py 自动构建）"
                },
            )

    return application


app = create_app()