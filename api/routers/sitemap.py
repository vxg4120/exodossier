"""GET /robots.txt and /sitemap.xml -- what crawlers may fetch, and the pages worth indexing.

Both are built from the route table's origin (``api.seo.site_origin``), so a domain move
(scripts/set_origin.py) moves them with everything else. The sitemap lists the static sections
from the same table, then the substantive target pages from ``api.queries.sitemap_targets``:
named confirmed planets and every planet or host with a recorded conflict, each at its one
preferred address (the canonical its page head declares), with the famous planets that /planets
lists (api/famous.py) first among them. Thin pages stay out.

The protocol caps a sitemap at 50,000 URLs; past ``CHUNK`` URLs, /sitemap.xml becomes a sitemap
index over /sitemap-1.xml, /sitemap-2.xml, ... The URL list is a handful of full-graph scans that
change only with the nightly rebuild, so it is memoised (``api.cache``) for ``SITEMAP_TTL_S``,
computed at start-up (api/main.py's lifespan) and again in the background once a rebuild is
noticed (api/graph_stamp.py). Its connection gives up on the rebuild's lock rather than waiting,
keeping the previous list in service. When the database cannot be asked and nothing is memoised
yet, the static sections are served alone, marked not to be cached, and nothing is memoised.

These routes sit outside /api and are registered before the SPA mount, so they win the match.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from xml.sax.saxutils import escape

import psycopg
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from api import famous, graph_stamp
from api.cache import RefreshingCache
from api.deps import bounded_db
from api.entity_head import target_path
from api.queries import sitemap_targets
from api.seo import load_routes, site_origin

log = logging.getLogger("api.sitemap")

router = APIRouter(tags=["crawlers"])

CHUNK = 45_000
SITEMAP_TTL_S = 6 * 3600.0
_HEADERS = {"cache-control": "public, max-age=3600"}
# the sections-only list served while the database is down must not outlive the outage
_DEGRADED_HEADERS = {"cache-control": "no-store"}
_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def static_paths() -> list[str]:
    """The table's indexable sections: no catch-all, no noindex route, no route with a param."""
    return [
        r["pattern"]
        for r in load_routes()["routes"]
        if r["pattern"] != "*" and not r.get("noindex") and ":" not in r["pattern"]
    ]


def all_paths(targets: list[dict], famous_paths: Sequence[str] = ()) -> list[str]:
    """Sections first, then the famous planets (api/famous.py), then one path per planet, each
    once."""
    seen: set[str] = set()
    out = []
    for p in [*static_paths(), *famous_paths,
              *(target_path(t["preferred_id"]) for t in targets)]:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def chunks(paths: list[str], size: int | None = None) -> list[list[str]]:
    size = size or CHUNK
    return [paths[i : i + size] for i in range(0, len(paths), size)] or [[]]


def render_urlset(origin: str, paths: list[str]) -> str:
    urls = "".join(f"<url><loc>{escape(origin + p)}</loc></url>\n" for p in paths)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="{_NS}">\n{urls}</urlset>\n'


def render_index(origin: str, n_chunks: int) -> str:
    maps = "".join(
        f"<sitemap><loc>{escape(f'{origin}/sitemap-{i}.xml')}</loc></sitemap>\n"
        for i in range(1, n_chunks + 1)
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="{_NS}">\n{maps}'
        "</sitemapindex>\n"
    )


def render_robots(origin: str) -> str:
    # The API stays crawlable: a crawler that renders a target page fetches /api/target/... to
    # do it, and the Dataset JSON-LD in index.html points at /api downloads.
    return f"User-agent: *\nAllow: /\n\nSitemap: {origin}/sitemap.xml\n"


def _refresh() -> list[str]:
    # full-graph scans: minutes are allowed, a lock held by the rebuild is not waited on
    with bounded_db(connect_timeout_s=5, lock_timeout_ms=5000,
                    statement_timeout_ms=300_000) as conn:
        # the famous planets are named confirmed planets, so sitemap_targets lists them already;
        # they are added by their own paths as well so that a change to its filter (or a famous
        # planet the graph holds as a candidate) cannot drop the pages /planets links to
        famous_paths = [p["path"] for p in famous.compute(conn)["planets"]]
        return all_paths(sitemap_targets(conn), famous_paths)


sitemap_cache: RefreshingCache[list[str]] = RefreshingCache("sitemap", SITEMAP_TTL_S, _refresh)
graph_stamp.graph.on_change(sitemap_cache.expire)


def _paths() -> tuple[list[str], bool]:
    """The paths to list, and whether they are the full list (False: the sections alone).

    No request-scoped connection: a warm cache needs none, and a database that is down must not
    turn the sitemap into a 500."""
    graph_stamp.graph.check()
    try:
        return sitemap_cache.get(_refresh), True
    except psycopg.Error:
        log.warning("sitemap: database unavailable; serving the static sections alone",
                    exc_info=True)
        return static_paths(), False


def _xml(body: str, full: bool = True) -> Response:
    return Response(body, media_type="application/xml",
                    headers=_HEADERS if full else _DEGRADED_HEADERS)


@router.get("/robots.txt", include_in_schema=False)
def robots_txt():
    return Response(render_robots(site_origin()), media_type="text/plain", headers=_HEADERS)


@router.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml():
    paths, full = _paths()
    parts = chunks(paths)
    origin = site_origin()
    if len(parts) == 1:
        return _xml(render_urlset(origin, parts[0]), full)
    return _xml(render_index(origin, len(parts)), full)


@router.get("/sitemap-{n:int}.xml", include_in_schema=False)
def sitemap_chunk(n: int):
    paths, _full = _paths()
    parts = chunks(paths)
    if len(parts) == 1 or not 1 <= n <= len(parts):
        raise HTTPException(status_code=404, detail="no such sitemap")
    return _xml(render_urlset(site_origin(), parts[n - 1]))
