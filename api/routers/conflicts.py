"""GET /api/conflicts?type=disposition|radius|period|teff -- the browsable "nobody agrees" corpus.

Paginated (limit/offset + total). Every row deep-links to a target via its preferred_id. ``q``
narrows a list to the planets and hosts that go by what was typed, ``dramatic`` the disposition list
to the false positives that another catalog confirms, and ``min_sigma`` a list of numbers to the
rows that the published margins do not explain (identity/disagree.py). GET /api/conflicts.csv is the
same list as a file, whole.

The first disposition page is what the landing view (three dramatic rows) and the Conflicts view
(its first forty) both ask for on load, and building it means computing the whole ``conflicted``
set. That one page is memoised (``api.cache``) at its largest allowed size and sliced per
request, without a database connection; every other type, page and offset, and every filter, is
computed fresh.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from api import conflict_csv
from api.cache import RefreshingCache
from api.deps import OpenDb, optional_db, refresh_db
from api.queries import CONFLICT_TYPES, list_conflicts
from api.seo import site_origin

# Postgres binds a huge int as NUMERIC and rejects it in OFFSET (bigint out of range -> 500).
MAX_OFFSET = 1_000_000

router = APIRouter(tags=["conflicts"])

FIRST_PAGE_TTL_S = 300.0
FIRST_PAGE_ROWS = 200  # the endpoint's own upper bound on ``limit``


def _refresh_first_disposition_page() -> dict[str, Any]:
    with refresh_db() as conn:
        return list_conflicts(conn, "disposition", FIRST_PAGE_ROWS, 0)


first_disposition_page: RefreshingCache[dict[str, Any]] = RefreshingCache(
    "conflicts.disposition.first_page", FIRST_PAGE_TTL_S, _refresh_first_disposition_page
)


@router.get("/conflicts/types")
def conflict_types():
    """The conflict axes this catalog surfaces, with their plain-English descriptions."""
    return {
        "types": [
            {"type": k, "label": v["label"], "description": v["description"],
             "unit": v.get("unit")}
            for k, v in CONFLICT_TYPES.items()
        ]
    }


# What both routes below take: which list, and the filters on it.
ListType = Annotated[str, Query(description=" | ".join(CONFLICT_TYPES))]
Sought = Annotated[str, Query(max_length=100, description=(
    "only the planets and hosts that go by this: any part of a name, or the beginning of a TOI, "
    "CTOI, KOI, TIC, KIC, HD, HIP or Gaia number"))]
Dramatic = Annotated[bool, Query(description=(
    "only a FALSE POSITIVE against a CONFIRMED or KNOWN PLANET (the disposition list)"))]
MinSigma = Annotated[float, Query(ge=0, le=1000, description=(
    "only the rows whose two least compatible values, each with its published margin, are at least "
    "this many standard deviations apart (the lists of numbers); 3 is where astronomers begin to "
    "take a disagreement seriously"))]


def _filters(type: str, q: str, dramatic: bool, min_sigma: float) -> dict[str, Any]:
    """The filters that are set, as ``list_conflicts`` takes them. A list that does not exist, or a
    filter it does not have, is refused: an answer without the filter would pass for one with it."""
    if type not in CONFLICT_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"unknown conflict type {type!r}; expected one of {list(CONFLICT_TYPES)}",
        )
    if dramatic and type != "disposition":
        raise HTTPException(
            status_code=422, detail=f"dramatic is a filter of the disposition list, not of {type!r}"
        )
    if min_sigma and type == "disposition":
        raise HTTPException(
            status_code=422, detail="min_sigma is a filter of the lists of numbers: a verdict has "
            "no margin"
        )
    asked = {"q": q.strip(), "dramatic": dramatic, "min_sigma": min_sigma}
    return {name: value for name, value in asked.items() if value}


@router.get("/conflicts")
def get_conflicts(
    open_db: Annotated[OpenDb, Depends(optional_db)],
    type: ListType = "disposition",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
    q: Sought = "",
    dramatic: Dramatic = False,
    min_sigma: MinSigma = 0,
):
    filters = _filters(type, q, dramatic, min_sigma)
    if type == "disposition" and offset == 0 and not filters:
        page = first_disposition_page.get(
            lambda: list_conflicts(open_db(), "disposition", FIRST_PAGE_ROWS, 0)
        )
        return {**page, "rows": page["rows"][:limit], "limit": limit}
    return list_conflicts(open_db(), type, limit, offset, **filters)


@router.get("/conflicts.csv", response_class=Response,
            responses={200: {"content": {"text/csv": {}}}})
def get_conflicts_csv(
    open_db: Annotated[OpenDb, Depends(optional_db)],
    type: ListType = "disposition",
    q: Sought = "",
    dramatic: Dramatic = False,
    min_sigma: MinSigma = 0,
):
    """Every row the filters keep, as a file for a spreadsheet or a notebook.

    It is made before its first byte is sent: one row per planet is a few hundred kilobytes at most,
    and a stream that failed on the way would leave a reader with a list that is cut short and does
    not say so."""
    filters = _filters(type, q, dramatic, min_sigma)
    page = list_conflicts(open_db(), type, None, 0, **filters)
    name = conflict_csv.filename(type, page["as_of"] or "", **filters)
    return Response(
        conflict_csv.render(page, CONFLICT_TYPES[type]["attribute"], site_origin()),
        media_type="text/csv",
        headers={"content-disposition": f'attachment; filename="{name}"'},
    )
