"""One process that serves both the API and the built React app.

    /api/...   the FastAPI app from app.main (same routes the Vite proxy uses)
    /...       files from frontend/dist, with index.html for unknown paths so
               React Router deep links such as /insights work after a refresh.

Build the frontend first:  cd frontend && npm run build
Run:                       uvicorn app.web:app --port 8000
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.main import app as api
from app.main import lifespan as api_lifespan

DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    # A mounted sub-app's own lifespan never runs, so run it here.
    async with api_lifespan(api):
        yield


def create_app(dist: Path = DIST) -> FastAPI:
    web = FastAPI(title="Payment and Expense Tracker (web)", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    web.add_middleware(SecurityHeaders)
    web.mount("/api", api)  # interactive docs stay at /api/docs

    @web.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path == "api" or path.startswith("api/"):
            return JSONResponse({"code": "NOT_FOUND", "message": "Not found"}, 404)
        root = dist.resolve()
        target = (root / path).resolve()
        if path and target.is_file() and root in target.parents:
            return FileResponse(target)
        index = root / "index.html"
        if not index.is_file():
            return JSONResponse({"code": "FRONTEND_NOT_BUILT",
                                 "message": "Run: cd frontend && npm run build"}, 503)
        return FileResponse(index)

    return web


app = create_app()
