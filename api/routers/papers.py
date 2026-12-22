"""GET /api/papers -- what the papers of the last weeks say of the catalog's planets.

The numbers that new papers changed on planets that were known, the first ones they gave, and the
planets they added (api/papers.py). They move when a nightly pull lands, so the response is
memoised like ``/api/stories``.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from api.cache import RefreshingCache
from api.deps import OpenDb, optional_db, refresh_db
from api.papers import latest_papers

router = APIRouter(tags=["papers"])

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
