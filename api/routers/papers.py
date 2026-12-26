"""GET /api/papers -- what the papers of the last weeks say of the catalog's planets, and
GET /papers.xml, the same as a feed.

The numbers that new papers changed on planets that were known, the first ones they gave, and the
planets they added (api/papers.py). They move when a nightly pull lands, so the response is
memoised like ``/api/stories``, and the feed (api/papers_feed.py) is written from it.
"""

import hashlib
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Response

from api import papers_feed
from api.cache import RefreshingCache
from api.deps import OpenDb, optional_db, refresh_db
from api.papers import latest_papers
from api.seo import site_origin

router = APIRouter(tags=["papers"])
feed = APIRouter(tags=["crawlers"])  # at the root, ahead of the SPA mount (api/main.py)

PAPERS_TTL_S = 300.0


def _refresh_papers() -> dict[str, Any]:
    with refresh_db() as conn:
        return latest_papers(conn)


papers_cache: RefreshingCache[dict[str, Any]] = RefreshingCache(
    "papers", PAPERS_TTL_S, _refresh_papers
)


@router.get("/papers")
def get_papers(open_db: Annotated[OpenDb, Depends(optional_db)]):
    return papers_cache.get(lambda: latest_papers(open_db()))


@feed.get(papers_feed.PATH, include_in_schema=False)
def get_feed(open_db: Annotated[OpenDb, Depends(optional_db)],
             if_none_match: Annotated[str | None, Header()] = None):
    """A reader asks every hour or so for what changes once a week: it is told so in a line."""
    text = papers_feed.render(get_papers(open_db), site_origin())
    version = hashlib.sha256(text).hexdigest()[:16]
    headers = {"cache-control": "public, max-age=1800", "etag": f'"{version}"'}
    # the proxy adds how it packed the file to the version it sends on, so it need not be all of it
    if version in (if_none_match or ""):
        return Response(status_code=304, headers=headers)
    return Response(text, media_type="application/atom+xml", headers=headers)
