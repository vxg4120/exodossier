"""FastAPI application entrypoint. ``uvicorn api.main:app --port 8700`` / ``TestClient(app)``.

Wires the read-only routers under ``/api`` and, when a built SPA exists at ``web/dist``, serves it
statically at ``/`` for single-process demo mode (the API routers are registered first, so
``/api/*`` always wins the match; unknown ``/api/*`` paths keep their real JSON 404 rather than the
SPA shell). CORS is open for GET so third-party sites and agents can read the public catalog.

This is the conflict-aware provenance layer: it surfaces where the exoplanet archives disagree,
with full provenance — it does not yet adjudicate or confirm.
"""

import logging
import pathlib
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api import roman as roman_page
from api.head_method import HeadMethod
from api.routers import (
    attribution,
    conflicts,
    lightcurves,
    papers,
    planets,
    roman,
    search,
    share,
    sitemap,
    stats,
    stories,
    target,
    twoskies,
)

log = logging.getLogger("api.main")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # The landing page's expensive responses are computed once, now, on daemon threads, so the
    # first visitor after a restart (or a deploy) is served from memory like everyone else.
    stats.stats_cache.warm(keep_warm=True)
    stories.stories_cache.warm(keep_warm=True)
    papers.papers_cache.warm(keep_warm=True)
    conflicts.first_disposition_page.warm(keep_warm=True)
    # the first crawler to ask for /sitemap.xml must not wait on its full-graph scans
    sitemap.sitemap_cache.warm(keep_warm=True)
    # else the first visitor to /roman after a rebuild gets the numbers of the visit before theirs,
    # however many nights old
    roman_page.summary_cache.warm(keep_warm=True)
    roman_page.sky_cache.warm(keep_warm=True)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="ExoDossier · Exoplanet Conflict Explorer API",
    description=(
        "Read-only JSON API over the ExoDossier identity graph: canonical stars/candidates, the "
        "full TIC/TOI/CTOI/KOI/Gaia crosswalk, per-source assertions, and the cross-source "
        "conflict corpus. Surfaces disagreement with provenance; does not adjudicate."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "HEAD", "OPTIONS"],
    allow_headers=["*"],
)
app.add_middleware(HeadMethod)


@app.exception_handler(psycopg.OperationalError)
async def database_unavailable(request: Request, exc: psycopg.OperationalError) -> JSONResponse:
    """The database is down, or a limit of api/deps.py was hit (a lock, a slow statement). Neither
    lasts, so the answer says when to ask again; a 500 would say that the request is broken."""
    log.warning("%s: database unavailable: %s", request.url.path, exc)
    return JSONResponse({"detail": "the catalog is unavailable"}, status_code=503,
                        headers={"Retry-After": "10"})


app.include_router(stats.router, prefix="/api")
app.include_router(stories.router, prefix="/api")
app.include_router(papers.router, prefix="/api")
app.include_router(search.router, prefix="/api")
app.include_router(target.router, prefix="/api")
app.include_router(conflicts.router, prefix="/api")
app.include_router(attribution.router, prefix="/api")
app.include_router(twoskies.router, prefix="/api")
app.include_router(lightcurves.router, prefix="/api")
app.include_router(planets.router, prefix="/api")
app.include_router(roman.router, prefix="/api")
# /robots.txt, /sitemap.xml, the feed and the share cards at the root, ahead of the SPA mount below
app.include_router(sitemap.router)
app.include_router(papers.feed)
app.include_router(share.router)


@app.get("/api/health", tags=["health"])
def health():
    return {"status": "ok", "service": "exodossier-api"}


_WEB_DIST = pathlib.Path(__file__).resolve().parent.parent / "web" / "dist"
if (_WEB_DIST / "index.html").exists():
    from urllib.parse import quote, unquote

    import anyio
    import anyio.to_thread
    from anyio.lowlevel import RunVar
    from fastapi.responses import HTMLResponse, RedirectResponse
    from fastapi.staticfiles import StaticFiles

    from api import entity_head, famous, first_paint
    from api.seo import match, render_head, site_origin

    # The shell is read once here; every SPA response is rendered from this string.
    _SHELL = (_WEB_DIST / "index.html").read_text(encoding="utf-8")
    first_paint.pages()  # read now as well: it names the files of the same build

    # Head lookups get a few threads of their own rather than the shared pool (40 threads, also
    # serving every sync endpoint and StaticFiles' reads of /assets/*): a crawler sweeping target
    # pages while the database is slow queues here instead of stalling the bundles. One per
    # event loop, as anyio keeps its own default limiter.
    _HEAD_THREADS = 8
    _head_limiter: RunVar[anyio.CapacityLimiter] = RunVar("exo_head_limiter")

    def _limiter() -> anyio.CapacityLimiter:
        try:
            return _head_limiter.get()
        except LookupError:
            limiter = anyio.CapacityLimiter(_HEAD_THREADS)
            _head_limiter.set(limiter)
            return limiter

    async def _shell_response(path: str, scope) -> HTMLResponse | RedirectResponse:
        """The shell with its head rewritten for ``path`` (api/seo.py): a deep link carries its own
        title and canonical, and a path no route matches is a real 404 with noindex, while the
        SPA inside still renders its NotFound view. A target page gets its planet's own head
        (api/entity_head.py), and an id that resolves to nothing is a 404 with noindex too; /planets
        gets the famous planets' list (api/famous.py) and /roman its numbers (api/roman.py). When
        the database cannot be asked within its bounds, the route's generic head is served
        instead. What makes the first paint comes along too (api/first_paint.py)."""
        query = scope.get("query_string", b"").decode("latin-1")
        asked = scope["raw_path"].decode("latin-1")
        if [unquote(part) for part in asked.removesuffix("/").split("/")] != (
                path.rstrip("/").split("/")):
            # //conflicts, say, or /index.html: StaticFiles finds a page there, and the app would
            # not. ``path`` has one slash at its start, so this stays on the site.
            tidy = quote(path, safe="/!$&'()*+,;=:@")
            return RedirectResponse(tidy + (f"?{query}" if query else ""), status_code=308)
        head = None
        entry = match(path)
        if entry is not None and entry["pattern"] == "/target/:id":
            head = await anyio.to_thread.run_sync(
                entity_head.lookup, entry["params"]["id"], site_origin(), limiter=_limiter()
            )
        elif entry is not None and entry["pattern"] == famous.PATH:
            head = await anyio.to_thread.run_sync(
                famous.lookup_head, site_origin(), limiter=_limiter()
            )
        elif entry is not None and entry["pattern"] == roman_page.PATH:
            head = await anyio.to_thread.run_sync(
                roman_page.lookup_head, site_origin(), limiter=_limiter()
            )
        missing = head is entity_head.MISSING
        body, status = render_head(_SHELL, path, head=None if missing else head, missing=missing)
        if entry is None:
            name = asked  # the page that says there is nothing here names the address
        else:
            name = head["body"]["heading"] if head and not missing else None
        body = first_paint.add(body, entry, query, name, found=not missing)
        return HTMLResponse(body, status_code=status, headers={"cache-control": "no-cache"})

    class _SpaStaticFiles(StaticFiles):
        """StaticFiles that falls back to the rendered shell so SPA deep links survive a hard
        refresh, while unknown ``/api/*`` paths keep their real JSON 404 instead of the shell."""

        async def get_response(self, path, scope):
            from starlette.exceptions import HTTPException as StarletteHTTPException

            is_api = path == "api" or path.startswith("api/")
            # Starlette normalises the mount root to "." before this call, so without it GET /
            # was the one shell served verbatim (and without no-cache) rather than rendered
            if not is_api and path in ("", ".", "index.html"):
                return await _shell_response("/", scope)
            try:
                response = await super().get_response(path, scope)
            except StarletteHTTPException as exc:
                if is_api or exc.status_code != 404:
                    raise
                return await _shell_response("/" + path, scope)
            if response.status_code == 404 and not is_api:
                response = await _shell_response("/" + path, scope)
            return response

    app.mount("/", _SpaStaticFiles(directory=str(_WEB_DIST), html=True), name="spa")
