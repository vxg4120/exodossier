"""GET /api/roman -- what the Nancy Grace Roman Space Telescope has imaged of this catalog.

``/roman`` is the page's numbers, ``/roman/sky`` its map, ``/roman/targets`` the paged list of
stars, and ``/target/{ident}/roman`` the public files one target's host star falls in. The first
two are cached until the graph is rebuilt (api/roman.py).
"""

import logging
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from api import roman
from api.deps import get_db

log = logging.getLogger("api.roman")

MAX_OFFSET = 1_000_000

router = APIRouter(tags=["roman"])


def _cached(read):
    try:
        return read()
    except psycopg.Error as exc:
        log.warning("roman: database unavailable", exc_info=True)
        raise HTTPException(status_code=503, detail="the catalog is unavailable") from exc


@router.get("/roman")
def get_roman():
    return _cached(roman.cached_summary)


@router.get("/roman/sky")
def get_roman_sky():
    # Tens of thousands of numbers and names, all fit for JSON as they are. FastAPI would first
    # look at each of them, on the event loop, with every other request waiting.
    return JSONResponse(_cached(roman.cached_sky))


@router.get("/roman/targets")
def get_roman_targets(
    db: Annotated[psycopg.Connection, Depends(get_db)],
    kind: Annotated[str, Query(description=" | ".join(roman.KINDS))] = "planets",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
):
    if kind not in roman.KINDS:
        raise HTTPException(
            status_code=422,
            detail=f"unknown kind {kind!r}; expected one of {list(roman.KINDS)}",
        )
    return roman.targets(db, kind, limit, offset)


@router.get("/target/{ident}/roman")
def get_target_exposures(
    ident: str,
    db: Annotated[psycopg.Connection, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
):
    found = roman.exposures(db, ident, limit, offset)
    if found is None:
        raise HTTPException(status_code=404, detail=f"No target resolves for {ident!r}")
    return found
