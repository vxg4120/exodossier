"""GET /api/planets/famous -- the planets people search for by name, and what each archive says.

The list lives in api/famous.py (the SPA does not carry its own copy); the payload is cached
there and dropped on a graph rebuild. When the database cannot be asked and nothing is cached,
the answer is a 503 rather than an empty list that would read as "none of them exist".
"""

import logging

import psycopg
from fastapi import APIRouter, HTTPException

from api import famous

log = logging.getLogger("api.planets")

router = APIRouter(tags=["planets"])


@router.get("/planets/famous")
def get_famous_planets():
    try:
        return famous.payload()
    except (psycopg.Error, famous.FamousUnavailable) as exc:
        log.warning("famous planets: database unavailable", exc_info=True)
        raise HTTPException(status_code=503, detail="the catalog is unavailable") from exc
