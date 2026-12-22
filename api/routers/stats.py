"""GET /api/stats -- graph totals, cross-source conflict counts, and the ingestion ledger.

The graph changes only on the nightly rebuild, while Overview, Conflicts and About each ask for
these numbers on load and the conflict counts are three full-graph aggregates — so the response
is memoised (``api.cache``): warmed at start-up, served from memory, refreshed in the background
once stale, and computed once when several cold requests arrive together. A request opens a
connection only to compute, so the numbers in memory are served while the database is down.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from api.cache import RefreshingCache
from api.deps import OpenDb, optional_db, refresh_db
from api.queries import catalog_stats

router = APIRouter(tags=["stats"])

STATS_TTL_S = 300.0


def _refresh_stats() -> dict[str, Any]:
    with refresh_db() as conn:
        return catalog_stats(conn)


stats_cache: RefreshingCache[dict[str, Any]] = RefreshingCache("stats", STATS_TTL_S, _refresh_stats)


@router.get("/stats")
def get_stats(open_db: Annotated[OpenDb, Depends(optional_db)]):
    return stats_cache.get(lambda: catalog_stats(open_db()))
